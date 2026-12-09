import React from "react";
import { ArrowRight, ArrowUpRight, ChevronDown } from "lucide-react";
import { QaFinding, SYNTHETIC_NOTE } from "../Evidence";
import { PublicLink } from "../PublicShell";
import { INDUSTRIES, SERVICES } from "../phase33content";
import { PLATFORM_CAPABILITIES } from "../content";
import { HeroWorkbench, type WorkbenchBeat } from "../home/HeroWorkbench";
import { MaskedLines, ShowcaseStage } from "../home/PrototypeHero";
import { setupScrollProgress } from "../progress";
import { prefersReducedMotion } from "../motion";

type Props = { onNavigate: (to: string) => void };

/**
 * The public homepage.
 *
 * ── What this page is arguing ───────────────────────────────────────────────
 *
 * Phase 36.3 built a page that reasoned well and looked like a specification
 * document: navy bands of ruled text, one product panel, no atmosphere. The
 * owner's verdict was that it was not visually competitive with an international
 * language-technology company, and that is a fair reading of the screenshots.
 *
 * 36.3.1 keeps the argument — a translation is a controlled process, and a
 * controlled process leaves a record — and rebuilds the *experience* of it:
 *
 *   * a cinematic hero with an original network motif, an assembled workspace
 *     and a staggered entrance;
 *   * fifteen beats whose compositions genuinely differ (a chain, a console,
 *     a document spread, a spec sheet, a specimen, an accordion index);
 *   * motion at three deliberate levels, repaired so that scroll entrances
 *     actually fire on approach rather than at page load;
 *   * the full institutional story, stated accurately.
 *
 * ── The rules this file obeys, without exception ────────────────────────────
 *
 *  1. **Nothing claims a capability the merged code does not have.** Every
 *     product sentence traces to a `PLATFORM_CAPABILITIES` entry. Interfaces are
 *     labelled illustrations. No customer, logo, testimonial, case study, award,
 *     certification, endorsement, percentage improvement, SLA, price, plan limit
 *     or availability guarantee appears anywhere.
 *  2. **The owner-supplied network figure is not on this page.** The institution
 *     section says, in the page, that it is not a count of platform users and
 *     that no figure for it is published here.
 *  3. **Certified work is scoped, not promised.** It is described as subject to
 *     the requirements of the receiving authority and applicable jurisdiction —
 *     the same language the service pages use.
 *  4. **Illustrations are visibly illustrations.** Every synthetic surface
 *     carries a badge and a note; no shape reads as a seal, a certificate or an
 *     accreditation mark.
 *  5. **Nothing is hidden pending an animation.** Motion only ever animates
 *     elements *into* place from a transform, and only when the runtime has
 *     armed them. With JavaScript off, or reduced motion on, the page is
 *     complete and static.
 */

const Arrow: React.FC<{ size?: number }> = ({ size = 17 }) => (
  <ArrowRight size={size} aria-hidden="true" className="vc-icon-directional" />
);

/** Section heading, with the editorial clause in Newsreader italic. */
const Heading: React.FC<{ children: React.ReactNode; className?: string; id?: string }> = ({
  children,
  className,
  id,
}) => (
  <h2 id={id} className={className ? `hp-h2 ${className}` : "hp-h2"}>
    {children}
  </h2>
);

const Eyebrow: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="hp-eyebrow">{children}</div>
);

/* ── Hero ─────────────────────────────────────────────────────────────────── */

/** The hero's four ruled facts. Its footer, not a third paragraph. */
const HERO_FACTS = [
  { term: "CAT and translation management", detail: "One pipeline, ingestion to delivery." },
  { term: "Review, quality and evidence", detail: "A record behind every delivered file." },
  { term: "SSO, SCIM and MFA", detail: "Organisation identity, role-scoped." },
  { term: "API and signed webhooks", detail: "Scoped credentials, idempotent writes." },
];

/**
 * The hero's entrance order.
 *
 * Six beats, each `data-seq`-numbered so the runtime can stage them in one
 * compositor pass. The order is the reading order of the composition: atmosphere,
 * then the words, then the machine, then the details, then the exits. Nothing
 * appears after ~1.6s, because a hero that is still assembling while the reader
 * is reading has already failed.
 */
export const HeroSequence: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => {
  /*
   * The hero's one signature sequence.
   *
   * 36.3.3 gave the hero masked type plus scroll-linked depth plus a network
   * field plus two floating chips: four things moving, none of them saying
   * anything about translation. The 36.4 brief is explicit that the hero should
   * have ONE animation that reads as a product operation.
   *
   * So the panel advances through six beats of real interface state — file
   * arrives, segments populate, review resolves, QA clears, delivery stamps —
   * on a single timer that runs once and stops. It is not a loop, so it needs no
   * pause control, and it does not restart.
   *
   * Reduced motion skips to the completed beat: the panel is a `role="group"`
   * whose every value is already in the markup, so the sequence is a
   * demonstration, never a dependency.
   */
  /*
   * The panel starts DELIVERED, not empty.
   *
   * Starting at beat 0 meant the segments, the file row and the delivery stamp
   * were all `opacity: 0` until the first timer fired. With scripting off the
   * hero illustration was a frame containing nothing — the prerendered HTML
   * shipped an empty workbench. Starting at 5 makes the complete operation the
   * baseline; the sequence then replays from the beginning only when the client
   * is actually going to run it.
   */
  const [beat, setBeat] = React.useState<WorkbenchBeat>(() =>
    // Delivered is the baseline: during prerendering there is no window, so the
    // static HTML ships a complete panel rather than an empty frame. Only a live
    // client that is willing to animate starts from the opening beat, which also
    // avoids flashing the end state before the sequence rewinds.
    typeof window === "undefined" || prefersReducedMotion() ? 5 : 0,
  );

  React.useEffect(() => {
    if (prefersReducedMotion()) return;
    const timers = [
      window.setTimeout(() => setBeat(1), 520),
      window.setTimeout(() => setBeat(2), 1180),
      window.setTimeout(() => setBeat(3), 2140),
      window.setTimeout(() => setBeat(4), 2820),
      window.setTimeout(() => setBeat(5), 3480),
    ];
    return () => timers.forEach(window.clearTimeout);
  }, []);

  return (
    <section className="hp-hero" data-surface="dark" data-ambient>
      {/* Atmosphere: one static gradient wash and a technical grid. Deliberately
          no particle field — it is decorative, it says nothing about translation,
          and the brief names it as the kind of thing to cut. */}
      <div className="hp-hero__wash" aria-hidden="true" />
      <div className="hp-hero__grid" aria-hidden="true" />

      <div className="vc-container hp-hero__inner">
        <div className="hp-hero__claim">
          <p className="hp-hero__inst">
            <span className="hp-hero__inst-mark" aria-hidden="true" />
            Translation Management Unit · Afghan Notary Public
          </p>

          <h1 className="hp-hero__title">
            <MaskedLines
              lines={[
                <>Translation</>,
                <>operations,</>,
                <em key="em" className="hp-hero__line--em">built for professional control.</em>,
              ]}
            />
          </h1>

          <p className="hp-hero__lede">
            VeritasCAT brings translation, project management, terminology, review and quality
            assurance into one connected environment &mdash; supported by the professional
            expertise of the Translation Management Unit of Afghan Notary Public.
          </p>

          <div className="vc-btn-row hp-hero__actions">
            <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent vc-btn--lg">
              Explore the platform <Arrow />
            </PublicLink>
            <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark vc-btn--lg">
              Professional translation services
            </PublicLink>
          </div>

          <div className="hp-hero__routes">
            <a className="hp-hero__route" href="#offerings">
              One institution, three ways to work
              <Arrow size={15} />
            </a>
            {/* The third route into the institution. It lives here rather than in
                the button row: two CTAs are the action, this is the alternative. */}
            <PublicLink
              to="/enterprise-solutions"
              onNavigate={onNavigate}
              className="hp-hero__route p31-inline-link"
            >
              Integrated enterprise solutions
              <Arrow size={15} />
            </PublicLink>
          </div>
        </div>

        {/* The one large object. It is the largest element on the page after the
            headline, and it is the only thing on the page that has a beginning,
            a middle and an end. */}
        <div className="hp-hero__stage">
          <HeroWorkbench beat={beat} />
        </div>
      </div>

      {/* Four facts, set as a single ruled band rather than four cards. */}
      <div className="vc-container">
        <dl className="hp-hero__spec">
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
};

/* ── Institutional relationship ───────────────────────────────────────────── */

const INSTITUTION = [
  {
    index: "01",
    name: "Afghan Notary Public",
    role: "Institutional foundation",
    detail:
      "The notarial institution the language work is accountable to. Official and certified material is handled within that institutional context.",
  },
  {
    index: "02",
    name: "TMU",
    role: "Language services",
    detail:
      "The Translation Management Unit: the operating unit that scopes a project, staffs it through the professional network and delivers it.",
  },
  {
    index: "03",
    name: "VeritasCAT",
    role: "Technology platform",
    detail:
      "The CAT and translation-management software the work runs on: editing, memory, terminology, review, quality and delivery.",
  },
];

/*
 * The institutional chain, drawn.
 *
 * ANP → TMU → VeritasCAT is a real structural relationship, not decoration, so
 * the motion has to teach it: the connector between two nodes draws itself and
 * then the next node arrives, top-down, as the reader scrolls the section. It is
 * driven by the same `--vc-p` value as everything else, so it inherits reduced
 * motion and off-screen pausing for free, and it cannot run away from the
 * reader's own pace.
 *
 * The diagram is fully legible with the motion off: the nodes, their roles and
 * the connectors are all present in the markup, and the CSS only animates a
 * scale on the connector rule. Nothing is revealed that is not also stated.
 */
const InstitutionalStrip: React.FC = () => {
  const chainRef = React.useRef<HTMLElement>(null);
  React.useEffect(() => {
    const root = chainRef.current;
    if (!root) return;
    return setupScrollProgress(root);
  }, []);

  return (
  <section className="hp-rel" data-ambient data-progress ref={chainRef} aria-labelledby="hp-rel-title">
    <div className="vc-container">
      <div className="hp-rel__head" data-reveal>
        <Eyebrow>The institution behind the platform</Eyebrow>
        <Heading id="hp-rel-title">
          One foundation. <em>Three responsibilities.</em>
        </Heading>
      </div>

      <ol className="hp-rel__chain" data-reveal-group>
        {INSTITUTION.map((node, i) => (
          <li key={node.name} className="hp-rel__node" data-reveal>
            <span className="hp-rel__index" aria-hidden="true">{node.index}</span>
            <div className="hp-rel__body">
              <span className="hp-rel__role">{node.role}</span>
              <h3 className="hp-rel__name">{node.name}</h3>
              <p className="hp-rel__detail">{node.detail}</p>
            </div>
            {i < INSTITUTION.length - 1 && (
              <span className="hp-rel__link" aria-hidden="true">
                <i />
              </span>
            )}
          </li>
        ))}
      </ol>

      <p className="hp-rel__note" data-reveal>
        These are the institution&rsquo;s own three parts, described as they are structured. This is not a
        third-party endorsement, and no certification, accreditation or customer relationship is implied.
      </p>
    </div>
  </section>
  );
};

/* ── Three offerings ──────────────────────────────────────────────────────── */

const OFFERINGS = [
  {
    index: "01",
    kicker: "Subscription software",
    title: <>VeritasCAT <em>Platform</em></>,
    body:
      "CAT and translation management for translators, language-service providers, agencies and institutional teams. Editing, memory, terminology, review, quality and delivery in one system.",
    meta: ["Editor", "Memory", "Quality", "Delivery"],
    to: "/platform",
    cta: "Explore the platform",
    variant: "console",
  },
  {
    index: "02",
    kicker: "Project-based services",
    title: <>Professional <em>Translation Services</em></>,
    body:
      "Human translation and language projects managed by TMU: scoped against the material, staffed through the professional network, reviewed before delivery.",
    meta: ["Scope", "Staff", "Review", "Deliver"],
    to: "/services",
    cta: "Explore professional services",
    variant: "paper",
  },
  {
    index: "03",
    kicker: "Technology + expertise",
    title: <>Integrated <em>Enterprise Solutions</em></>,
    body:
      "The platform and managed service capacity considered together, around an organisation\u2019s own requirements. Scope and commercial structure remain subject to agreement.",
    meta: ["Assessed together"],
    to: "/enterprise-solutions",
    cta: "Explore integrated solutions",
    variant: "split",
  },
];

const Offerings: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => {
  // Same engine as the rest of the page: the section publishes `--vc-p`, and each
  // route's object animates against it at its own tempo.
  const offersRef = React.useRef<HTMLElement>(null);
  React.useEffect(() => {
    const root = offersRef.current;
    if (!root) return;
    return setupScrollProgress(root);
  }, []);

  return (
  <section id="offerings" className="hp-offers hp-sect" aria-labelledby="hp-offers-title" data-progress ref={offersRef}>
    <div className="vc-container">
      <div className="hp-sec-head" data-reveal>
        <Eyebrow>Three ways to work</Eyebrow>
        <Heading id="hp-offers-title">
          Different needs. <em>One institution.</em>
        </Heading>
        <p className="hp-lede">
          Software, managed language services, or the two together. Each is a real route into the
          institution, and each is scoped honestly: a subscription is not a project, and a project is
          not a subscription.
        </p>
      </div>

      <div className="hp-offers__list" data-reveal-group>
        {OFFERINGS.map((offer) => (
          <article key={offer.index} className={`hp-offer hp-offer--${offer.variant}`} data-reveal>
            <div className="hp-offer__label">
              <span className="hp-offer__index">{offer.index}</span>
              <span className="hp-offer__kicker">{offer.kicker}</span>
            </div>

            <div className="hp-offer__body">
              <h3 className="hp-offer__title">{offer.title}</h3>
              <p className="hp-offer__copy">{offer.body}</p>
              <ul className="hp-offer__meta">
                {offer.meta.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
            </div>

            {/* Each offering carries its own object. The console shows a
                workspace; the paper route shows a project sheet; the integrated
                route shows the two halves meeting. Three shapes, one section —
                the point of the redesign. */}
            <div className="hp-offer__object" aria-hidden="true">
              {offer.variant === "console" && (
                <div className="hp-obj-console">
                  <div className="hp-obj-console__bar">
                    <i /><i /><i />
                  </div>
                  <div className="hp-obj-console__grid">
                    {[0, 1, 2, 3].map((r) => (
                      <div key={r} className={`hp-obj-console__seg hp-obj-console__seg--${r % 3}`} />
                    ))}
                  </div>
                  <div className="hp-obj-console__foot">
                    <span /><span /><span />
                  </div>
                </div>
              )}
              {offer.variant === "paper" && (
                <div className="hp-obj-paper">
                  <div className="hp-obj-paper__head">
                    <span>Project</span>
                    <span>Sheet</span>
                  </div>
                  <div className="hp-obj-paper__rows">
                    {[92, 74, 84, 58].map((w, i) => (
                      <span key={i} style={{ width: `${w}%` }} />
                    ))}
                  </div>
                  <div className="hp-obj-paper__stamp">
                    <span>Scoped</span>
                    <span>Reviewed</span>
                  </div>
                </div>
              )}
              {offer.variant === "split" && (
                <div className="hp-obj-split">
                  <div className="hp-obj-split__half hp-obj-split__half--tech">
                    <span>Platform</span>
                  </div>
                  <div className="hp-obj-split__seam" />
                  <div className="hp-obj-split__half hp-obj-split__half--svc">
                    <span>Services</span>
                  </div>
                </div>
              )}
            </div>

            <div className="hp-offer__foot">
              <PublicLink to={offer.to} onNavigate={onNavigate} className="hp-link">
                {offer.cta} <Arrow size={16} />
              </PublicLink>
            </div>
          </article>
        ))}
      </div>
    </div>
  </section>
  );
};

/* ── Product showcase ─────────────────────────────────────────────────────── */

const SHOWCASE_POINTS = [
  "Source and target side by side, with inline tags preserved.",
  "Segment status and revision, so a stale write is rejected rather than merged.",
  "Translation memory measured before translation begins.",
  "Termbase concepts enforced per locale, not suggested in prose.",
  "Review decisions recorded against the finding that produced them.",
];

const Showcase: React.FC = () => (
  <section id="platform-showcase" className="hp-show" data-surface="dark" data-ambient aria-labelledby="hp-show-title">
    <div className="hp-show__glow" aria-hidden="true" />
    <div className="vc-container">
      <div className="hp-show__head">
        <div data-reveal>
          <Eyebrow>The product</Eyebrow>
          <Heading id="hp-show-title">
            A production environment, <em>not a text box.</em>
          </Heading>
        </div>
        <p className="hp-show__lede" data-reveal>
          The workspace is where control actually happens: a document opens, segments carry state,
          terminology is applied, and every decision is written down. This is the same interface the
          platform runs in production, illustrated with synthetic content.
        </p>
      </div>

      {/*
       * The five-state stage, promoted from the 36.3.2 prototype.
       *
       * The audit found this section was the homepage's biggest gap: a single
       * static preview and two static asides, so the page *showed* a product
       * without ever demonstrating one. The stage walks the real workflow —
       * Segment, Translate, Review, QA, Deliver — as one workspace that changes
       * state, with the state named on screen. It is stoppable, pauses on hover
       * and focus, and stops entirely when off screen.
       */}
      <div className="hp-show__stage" data-reveal>
        <ShowcaseStage />
      </div>

      <ul className="hp-show__points" data-reveal-group>
        {SHOWCASE_POINTS.map((point) => (
          <li key={point} data-reveal>{point}</li>
        ))}
      </ul>
    </div>
  </section>
);

/* ── Capabilities ─────────────────────────────────────────────────────────── */

const CAPABILITY_OBJECTS: Record<string, React.ReactNode> = {
  production: (
    <div className="hp-cap-obj">
      <div className="hp-cap-obj__flow">
        {["Ingest", "Segment", "Translate", "Review", "Export"].map((s, i) => (
          <span key={s} className={i < 3 ? "is-done" : undefined}>{s}</span>
        ))}
      </div>
      <div className="hp-cap-obj__line" aria-hidden="true" />
      <p className="hp-cap-obj__caption">DOCX · PPTX · XLSX · PDF · IDML · XLIFF · PO · RESX · JSON</p>
    </div>
  ),
  cat: (
    <div className="hp-cap-obj">
      <div className="hp-cap-obj__seg">
        <span className="hp-cap-obj__idx">042</span>
        <span className="hp-cap-obj__text">Replace the filter housing…</span>
        <span className="hp-chip hp-chip--attention">Review</span>
      </div>
      <div className="hp-cap-obj__seg hp-cap-obj__seg--done">
        <span className="hp-cap-obj__idx">043</span>
        <span className="hp-cap-obj__text">Torque the cover bolts…</span>
        <span className="hp-chip hp-chip--ok">Confirmed</span>
      </div>
    </div>
  ),
  tm: (
    <div className="hp-cap-obj">
      <div className="hp-cap-obj__meter"><i style={{ width: "38%" }} /></div>
      <div className="hp-cap-obj__meter"><i style={{ width: "61%" }} /></div>
      <p className="hp-cap-obj__caption">TM leverage 38% · confirmed 61% · measured before work begins</p>
    </div>
  ),
  quality: (
    <div className="hp-cap-obj">
      <div className="hp-cap-obj__score">
        <strong>92</strong><span>/100 · MQM profile v3</span>
      </div>
      <div className="hp-cap-obj__line" aria-hidden="true" />
      <p className="hp-cap-obj__caption">Categories weighted by severity, adjudication recorded</p>
    </div>
  ),
  workflow: (
    <div className="hp-cap-obj">
      <div className="hp-cap-obj__stages">
        {["Prepared", "Translated", "Reviewed", "Adjudicated", "Delivered"].map((s) => (
          <span key={s}>{s}</span>
        ))}
      </div>
    </div>
  ),
  reporting: (
    <div className="hp-cap-obj">
      <div className="hp-cap-obj__bars" aria-hidden="true">
        {[46, 72, 58, 88, 64, 79, 52].map((h, i) => (
          <i key={i} style={{ height: `${h}%` }} />
        ))}
      </div>
      <p className="hp-cap-obj__caption">Stored snapshot · period resolved once, re-readable later</p>
    </div>
  ),
  identity: (
    <div className="hp-cap-obj">
      <div className="hp-cap-obj__roles">
        {["Admin", "Project manager", "Translator", "Reviewer", "Client"].map((r) => (
          <span key={r}>{r}</span>
        ))}
      </div>
      <p className="hp-cap-obj__caption">Role-scoped and tenant-scoped, in the app and the database</p>
    </div>
  ),
  api: (
    <div className="hp-cap-obj">
      <div className="hp-cap-obj__code" aria-hidden="true">
        <span>POST /api/v1/jobs</span>
        <span>Idempotency-Key: 9f2c…</span>
        <span className="is-ok">202 Accepted · webhook signed</span>
      </div>
    </div>
  ),
};

const Capabilities: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section id="capabilities" className="hp-caps" aria-labelledby="hp-caps-title">
    <div className="vc-container">
      <div className="hp-sec-head" data-reveal>
        <Eyebrow>What the platform actually does</Eyebrow>
        <Heading id="hp-caps-title">
          Eight capabilities, <em>each one demonstrable.</em>
        </Heading>
        <p className="hp-lede">
          Every row below corresponds to shipped code and to a page that describes it in full. Where a
          capability is partial or not yet activated, the feature page says so rather than this summary
          smoothing it over.
        </p>
      </div>

      <p className="hp-fig-note vc-synthetic-note">{SYNTHETIC_NOTE}</p>

      <div className="hp-caps__split">
        {/* A sticky board rather than a grid of small cards. It holds its
            position while the list scrolls, so each row is read beside a
            demonstration instead of beside a second column of text. */}
        <div className="hp-caps__board" aria-hidden="true">
          <div className="hp-caps__board-frame">
            <div className="hp-caps__board-head">
              <span>Workspace</span>
              <i />
              <i />
            </div>
            <div className="hp-caps__board-grid">
              <div className="hp-caps__board-col">
                <span className="hp-caps__mini-title">Segments</span>
                {[88, 72, 94, 61, 80].map((w, i) => (
                  <span key={i} className={`hp-caps__mini-row${i === 1 ? " is-active" : ""}`} style={{ width: `${w}%` }} />
                ))}
              </div>
              <div className="hp-caps__board-col">
                <span className="hp-caps__mini-title">Quality</span>
                <span className="hp-caps__mini-score">92</span>
                <span className="hp-caps__mini-note">MQM profile v3</span>
                <span className="hp-caps__mini-title">Delivery</span>
                <span className="hp-caps__mini-row" style={{ width: "84%" }} />
                <span className="hp-caps__mini-row" style={{ width: "66%" }} />
              </div>
            </div>
            <div className="hp-caps__board-foot">
              <span>Synthetic data · illustration</span>
            </div>
          </div>
        </div>

        <ol className="hp-caps__list" data-reveal-group>
          {PLATFORM_CAPABILITIES.map((cap, i) => (
            <li key={cap.id} className="hp-cap" data-reveal>
              <div className="hp-cap__head">
                <span className="hp-cap__index" aria-hidden="true">
                  {String(i + 1).padStart(2, "0")}
                </span>
                <h3 className="hp-cap__title">{cap.title}</h3>
                {/* The anchor carries its own text rather than an aria-label:
                    a link whose only child is an icon is reported as having no
                    accessible name, and a visually-hidden span is both a real
                    name and a real hit target for the label. */}
                <PublicLink to={cap.to} onNavigate={onNavigate} className="hp-cap__link">
                  <span className="hp-cap__link-text">{cap.title} detail</span>
                  <ArrowUpRight size={16} aria-hidden="true" className="vc-icon-directional" />
                </PublicLink>
              </div>
              <p className="hp-cap__summary">{cap.summary}</p>
              <div className="hp-cap__object" data-illustration="synthetic">
                {CAPABILITY_OBJECTS[cap.id]}
              </div>
            </li>
          ))}
        </ol>
      </div>
    </div>
  </section>
);

/* ── Workflow ─────────────────────────────────────────────────────────────── */

const PROCESS = [
  {
    index: "01",
    name: "Preparation",
    detail:
      "Files are ingested and segmented, and leverage is measured against translation memory before work begins.",
    state: "Recorded",
    object: (
      <div className="hp-step-obj">
        <div className="hp-step-obj__row"><span>manual_pump_v4.docx</span><span className="hp-chip">Parsed</span></div>
        <div className="hp-step-obj__row"><span>1,204 segments</span><span className="hp-chip">Segmented</span></div>
        <div className="hp-step-obj__meter"><i style={{ width: "38%" }} /></div>
        <div className="hp-step-obj__caption">TM leverage 38% · measured before assignment</div>
      </div>
    ),
  },
  {
    index: "02",
    name: "Translation",
    detail:
      "Segment statuses and revision numbers track the work, with inline tags preserved and termbase terminology in view.",
    state: "Recorded",
    object: (
      <div className="hp-step-obj">
        <div className="hp-step-obj__seg">
          <span>042</span>
          <p>Remplacez le boîtier du filtre si le joint est comprimé.</p>
          <em className="hp-chip hp-chip--attention">Needs review</em>
        </div>
        <div className="hp-step-obj__seg">
          <span>043</span>
          <p>Serrez les boulons du capot à 12 Nm.</p>
          <em className="hp-chip hp-chip--ok">Confirmed</em>
        </div>
      </div>
    ),
  },
  {
    index: "03",
    name: "Review",
    detail:
      "A reviewer is assigned, checks the target against the source, and records a decision on each finding raised.",
    state: "Reviewed",
    object: (
      <div className="hp-step-obj">
        <div className="hp-step-obj__finding">
          <span className="hp-step-obj__sev">Major</span>
          <p>Approved term rendered with a synonym.</p>
          <span className="hp-step-obj__decision">Adjudicated</span>
        </div>
      </div>
    ),
  },
  {
    index: "04",
    name: "Quality",
    detail:
      "An evaluation against a versioned framework is scored and stored, and two-sided adjudication records the merged outcome rather than overwriting a reviewer.",
    state: "Adjudicated",
    object: (
      <div className="hp-step-obj">
        <div className="hp-step-obj__score">
          <strong>92</strong>
          <span>MQM profile v3</span>
        </div>
        <div className="hp-step-obj__cats">
          <span>Accuracy</span><span>Terminology</span><span>Style</span>
        </div>
      </div>
    ),
  },
  {
    index: "05",
    name: "Delivery",
    detail:
      "The package is assembled and handed over to the client role, with service-level windows tracked and escalations recorded.",
    state: "Delivered",
    object: (
      <div className="hp-step-obj">
        <div className="hp-step-obj__row"><span>Package assembled</span><span className="hp-chip hp-chip--ok">Signed</span></div>
        <div className="hp-step-obj__row"><span>Client handover</span><span className="hp-chip hp-chip--ok">Recorded</span></div>
        <div className="hp-step-obj__caption">Service window tracked · escalations recorded</div>
      </div>
    ),
  },
];

/*
 * The workflow, as one connected line.
 *
 * The five stages are a real sequence, so the section draws the spine of that
 * sequence and fills it as the reader advances — a progress bar that is also a
 * table of contents. Each stage's marker lights as the fill passes it, which is
 * the "controlled transition" the brief asks for: the reader is never moved, the
 * record simply catches up with where they are.
 *
 * `data-meet` (the 36.3 reveal-on-approach system) still does the entry work on
 * the stage blocks; this adds the connective layer on top.
 */
const Workflow: React.FC = () => {
  const flowRef = React.useRef<HTMLElement>(null);
  React.useEffect(() => {
    const root = flowRef.current;
    if (!root) return;
    return setupScrollProgress(root);
  }, []);

  return (
  <section id="workflow" className="hp-flow" data-progress ref={flowRef} aria-labelledby="hp-flow-title">
    <div className="vc-container">
      <div className="hp-sec-head" data-reveal>
        <Eyebrow>The work, from first file to final package</Eyebrow>
        <Heading id="hp-flow-title">
          Five stages. <em>Each one leaves a record.</em>
        </Heading>
        <p className="hp-lede">
          A project is not a file passed between people. It is a sequence of recorded states, and the
          platform holds the state of every one of them.
        </p>
      </div>

      <p className="hp-fig-note vc-synthetic-note">{SYNTHETIC_NOTE}</p>

      <ol className="hp-steps" data-meet>
        {PROCESS.map((step, i) => (
          <li key={step.index} className="hp-steps__item" data-meet-side={i % 2 === 0 ? "left" : "right"}>
            <div className="hp-steps__marker" aria-hidden="true">
              <span>{step.index}</span>
            </div>
            <div className="hp-steps__content">
              <div className="hp-steps__top">
                <h3 className="hp-steps__name">{step.name}</h3>
                <span className="hp-state">{step.state}</span>
              </div>
              <p className="hp-steps__detail">{step.detail}</p>
              <div className="hp-steps__object">{step.object}</div>
            </div>
          </li>
        ))}
      </ol>

      <p className="hp-flow__note" data-reveal>
        Stages are configured per project. Not every engagement runs every stage, and the platform does
        not claim that any of this work is autonomous — the decisions in it are made by people.
      </p>
    </div>
  </section>
  );
};

/* ── Quality and evidence ─────────────────────────────────────────────────── */

const FINDINGS = [
  {
    id: "S-118",
    severity: "major" as const,
    category: "Terminology",
    detail: "An approved termbase term was rendered with a synonym.",
    status: "Adjudicated" as const,
  },
  {
    id: "S-204",
    severity: "critical" as const,
    category: "Accuracy",
    detail: "A unit was omitted from a safety instruction, changing the meaning.",
    status: "Resolved" as const,
  },
  {
    id: "S-247",
    severity: "minor" as const,
    category: "Style",
    detail: "Register inconsistent with the approved style guide.",
    status: "Resolved" as const,
  },
];

/*
 * Quality findings, resolving in order.
 *
 * The three findings are synthetic and labelled as such, but the order matters:
 * critical first, then major, then minor — the order a review actually handles
 * them. The section advances each one from "raised" to its recorded status as the
 * reader scrolls, so the evidence document demonstrates adjudication instead of
 * merely displaying three finished rows.
 */
const Quality: React.FC = () => (
  <QualityBody />
);

const QualityBody: React.FC = () => {
  const qaRef = React.useRef<HTMLElement>(null);
  React.useEffect(() => {
    const root = qaRef.current;
    if (!root) return;
    return setupScrollProgress(root);
  }, []);

  return (
  <section id="quality" className="hp-qual" data-progress ref={qaRef} aria-labelledby="hp-qual-title">
    <div className="vc-container">
      <div className="hp-qual__grid">
        <div className="hp-qual__copy" data-reveal>
          <Eyebrow>Quality is a process, not an adjective</Eyebrow>
          <Heading id="hp-qual-title">
            Quality that is <em>evidenced,</em> not asserted.
          </Heading>
          <p className="hp-lede">
            An evaluation is scored against a versioned framework, findings carry a category and a
            severity, and a reviewer&rsquo;s decision is a record rather than a revision. When two
            assessors disagree, the adjudication writes down both the disagreement and the outcome.
          </p>

          <ul className="hp-qual__facts">
            <li><span>Framework</span><strong>MQM-style categories and severities, versioned</strong></li>
            <li><span>Evaluation</span><strong>Persisted against the profile that scored it</strong></li>
            <li><span>Adjudication</span><strong>Two-sided; the merged outcome is recorded</strong></li>
            <li><span>Reporting</span><strong>Stored snapshots, re-readable in their period</strong></li>
          </ul>

          <p className="hp-qual__caveat">
            An evaluation record is evidence of the process behind a translation. It is not a
            certification, and this page does not present it as one.
          </p>
        </div>

        {/* The objects: a findings sheet, a score, and a delivery record, arranged
            as an overlapping editorial spread rather than a card row. */}
        <div className="hp-qual__objects">
          <div className="hp-qual__doc hp-qual__doc--findings" data-reveal>
            <div className="hp-qual__doc-head">
              <span className="hp-qual__doc-title">Review findings</span>
              <span className="hp-qual__doc-ref">PRJ-0417</span>
            </div>
            {/* `QaFinding` already renders its own `<li>`; wrapping it in a
                second one produced an empty list item for every finding. */}
            <ul>
              {FINDINGS.map((f) => (
                <QaFinding key={f.id} finding={f} />
              ))}
            </ul>
            <div className="hp-qual__doc-note vc-synthetic-note">{SYNTHETIC_NOTE}</div>
          </div>

          <div className="hp-qual__doc hp-qual__doc--score" data-reveal>
            <span className="hp-qual__doc-title">Evaluation</span>
            <div className="hp-qual__score">
              <strong>92</strong>
              <span>/ 100</span>
            </div>
            <div className="hp-qual__bars" aria-hidden="true">
              {[
                ["Accuracy", 96],
                ["Terminology", 88],
                ["Style", 94],
                ["Fluency", 91],
              ].map(([label, val]) => (
                <div key={String(label)}>
                  <span>{label}</span>
                  <i><b style={{ width: `${val}%` }} /></i>
                </div>
              ))}
            </div>
            <div className="hp-qual__doc-note vc-synthetic-note">{SYNTHETIC_NOTE}</div>
          </div>

          <div className="hp-qual__doc hp-qual__doc--record" data-reveal>
            <span className="hp-qual__doc-title">Delivery record</span>
            <ul className="hp-qual__record-list">
              {[
                ["01", "Scope and quotation agreed"],
                ["02", "Translation and revision"],
                ["03", "Linguistic quality evaluated"],
                ["04", "Package delivered"],
              ].map(([n, label]) => (
                <li key={n}>
                  <span className="hp-qual__record-n">{n}</span>
                  <span>{label}</span>
                  <span className="hp-qual__record-tick" aria-hidden="true">✓</span>
                </li>
              ))}
            </ul>
            <div className="hp-qual__doc-note vc-synthetic-note">{SYNTHETIC_NOTE}</div>
          </div>
        </div>
      </div>
    </div>
  </section>
  );
};

/* ── Multilingual specimen ────────────────────────────────────────────────── */

const SPECIMENS = [
  {
    lang: "English",
    tag: "en",
    dir: "ltr" as const,
    headline: "Every delivered file carries the record of how it was made.",
    body: "Scope, revision, review decision and evaluation, held against the project rather than in someone's inbox.",
  },
  {
    lang: "Dari",
    tag: "fa-AF",
    dir: "rtl" as const,
    headline: "\u0647\u0631 \u0633\u0646\u062f \u062a\u062d\u0648\u06cc\u0644\u200c\u0634\u062f\u0647\u060c \u0633\u0627\u0628\u0642\u0647\u0654 \u062a\u0647\u06cc\u0647\u0654 \u062e\u0648\u062f \u0631\u0627 \u0628\u0627 \u062e\u0648\u062f \u062f\u0627\u0631\u062f.",
    body: "\u062f\u0627\u0645\u0646\u0647\u060c \u062a\u062c\u062f\u06cc\u062f \u0646\u0638\u0631\u060c \u062a\u0635\u0645\u06cc\u0645 \u0628\u0627\u0632\u0628\u06cc\u0646\u06cc \u0648 \u0627\u0631\u0632\u06cc\u0627\u0628\u06cc\u060c \u0628\u0647 \u067e\u0631\u0648\u0698\u0647 \u0648\u0627\u0628\u0633\u062a\u0647 \u0627\u0633\u062a.",
  },
  {
    lang: "Pashto",
    tag: "ps",
    dir: "rtl" as const,
    headline: "\u0647\u0631\u0647 \u0633\u067e\u0627\u0631\u0644 \u0634\u0648\u06cc \u062f\u0648\u06a9\u0648\u0645\u0646\u067c \u062f \u062e\u067e\u0644 \u062c\u0648\u0693\u0648\u0644\u0648 \u0631\u06cc\u06a9\u0627\u0631\u0689 \u0644\u0631\u06cc.",
    body: "\u0627\u0648\u0631\u06d0\u060c \u0628\u06cc\u0627\u06a9\u062a\u0644\u06cc\u0646\u0647\u060c \u062f \u06a9\u062a\u0646\u06d0 \u067e\u0631\u06cc\u06a9\u0644\u06cc\u0645\u0647 \u0627\u0648 \u0627\u0631\u0632\u06d0\u0646\u0647\u060c \u067e\u0631 \u067e\u0631\u0648\u0698\u06d0 \u067e\u0648\u0631\u06d0 \u062a\u06cc\u0627\u0631\u0647 \u062f\u06d0.",
  },
];

/*
 * Direction demo: one sentence, two directions.
 *
 * The sentence is the Dari specimen already used above — no new claims, no
 * machine-translated filler. Only the container's `dir` changes; the markup of
 * the document window around it is the same both times, which is what makes the
 * point: direction is a property of the content flow, and everything laid out
 * inside it moves with it.
 */
const DirectionDemo: React.FC = () => {
  const [rtl, setRtl] = React.useState(true);

  return (
    <div className="hp-dirdemo" data-reveal>
      <div className="hp-dirdemo__head">
        <span className="hp-dirdemo__label">Direction</span>
        <div className="hp-dirdemo__switch" role="group" aria-label="Text direction">
          <button
            type="button"
            className="hp-dirdemo__btn"
            aria-pressed={!rtl}
            onClick={() => setRtl(false)}
          >
            Left to right
          </button>
          <button
            type="button"
            className="hp-dirdemo__btn"
            aria-pressed={rtl}
            onClick={() => setRtl(true)}
          >
            Right to left
          </button>
        </div>
      </div>

      {/* A dark glass window, deliberately — it matches the specimen panels
          above it. The tag chip is the one light element inside it, so its ink
          is set where it cannot lose to the dark-surface text cascade; see
          `.hp-dirdemo .hp-dirdemo__tag` in the stylesheet. */}
      <div
        className="hp-dirdemo__win"
        dir={rtl ? "rtl" : "ltr"}
        lang="fa-AF"
      >
        <div className="hp-dirdemo__winbar">
          <span className="hp-dirdemo__dots" aria-hidden="true"><i /><i /><i /></span>
          <span className="hp-dirdemo__file">manual_pump_v4.docx</span>
          <span className="hp-dirdemo__tag">{rtl ? "RTL" : "LTR"}</span>
        </div>
        <div className="hp-dirdemo__body">
          <p className="hp-dirdemo__para">
            {/* The file name is isolated so it keeps Latin order in both
                directions: the sentence flows, the identifier does not scramble. */}
            <bdi className="hp-dirdemo__ident" dir="ltr">manual_pump_v4.docx</bdi>
            <span className="hp-dirdemo__headline">{SPECIMENS[1].headline}</span>
          </p>
          {/* The whole readout is one Latin-script run. Isolating it as a single
              unit keeps "fa-AF · 412 segments · 38% leverage" in that order;
              isolating only the language tag left the neutral separators free to
              be reordered by the RTL paragraph, which produced
              "segments · 38% leverage 412 · fa-AF". */}
          <p className="hp-dirdemo__meta">
            <bdi dir="ltr">fa-AF · 412 segments · 38% leverage</bdi>
          </p>
        </div>
      </div>

      <p className="hp-dirdemo__note">
        The same markup in both directions. Flipping the container re-aligns the text, mirrors the
        document chrome and reverses the row order; the Latin identifiers stay readable because they
        are isolated, not because they were re-typed.
      </p>
    </div>
  );
};

const Language: React.FC = () => (
  <section id="language" className="hp-lang" data-surface="dark" data-ambient aria-labelledby="hp-lang-title">
    <div className="hp-lang__glow" aria-hidden="true" />
    <div className="vc-container">
      <div className="hp-sec-head hp-sec-head--on-dark" data-reveal>
        <Eyebrow>Script and direction</Eyebrow>
        <Heading id="hp-lang-title">
          Script is part of <em>the specification.</em>
        </Heading>
        <p className="hp-lede">
          Bilingual work in this region runs between Latin and Arabic-script languages, and the two do
          not lay out the same way. Direction, joining behaviour, line height and the treatment of
          identifiers are engineering problems, not a translation detail.
        </p>
      </div>

      <div className="hp-specimen" data-reveal-group>
        {SPECIMENS.map((spec) => (
          <article
            key={spec.tag}
            className={`hp-specimen__panel hp-specimen__panel--${spec.dir}`}
            data-reveal
          >
            <div className="hp-specimen__bar">
              {/* The label is English chrome ("Dari", "Pashto"); only the body is in the language itself. */}
              <span className="hp-specimen__lang">{spec.lang}</span>
              <span className="hp-specimen__code">{spec.tag}</span>
              <span className="hp-specimen__badge">{spec.dir === "rtl" ? "RTL" : "LTR"}</span>
            </div>
            <div className="hp-specimen__body" lang={spec.tag} dir={spec.dir}>
              <p className="hp-specimen__headline">{spec.headline}</p>
              <p className="hp-specimen__text">{spec.body}</p>
            </div>
          </article>
        ))}
      </div>

      {/* Mixed direction is the case that breaks quietly: an English product
          name, an identifier or a file name inside an Arabic sentence. The
          specimen shows the isolation rather than describing it. */}
      <div className="hp-lang__mixed" data-reveal>
        <span className="hp-lang__mixed-label">Mixed direction</span>
        <p lang="fa-AF" dir="rtl" className="hp-lang__mixed-text">
          {"\u0633\u0627\u0645\u0627\u0646\u0647\u0654 "}
          <bdi dir="ltr"><span className="hp-lang__ident">VeritasCAT</span></bdi>
          {" \u062f\u0631 "}
          <bdi dir="ltr"><span className="hp-lang__ident">manual_pump_v4.docx</span></bdi>
          {" \u0631\u0627 \u062f\u0631 \u067e\u0631\u0648\u0698\u0647\u0654 "}
          <bdi dir="ltr"><span className="hp-lang__ident">PRJ-0417</span></bdi>
          {" \u062b\u0628\u062a \u0645\u06cc\u200c\u06a9\u0646\u062f."}
        </p>
        <p className="hp-lang__mixed-note">
          A Latin identifier inside a right-to-left sentence is isolated so its characters keep their
          own order while the sentence flows around it.
        </p>
      </div>

      {/*
        The direction demo.
        The specimens above show three panels side by side, which proves the
        product *contains* the scripts but not that it handles direction. This
        flips one real Dari sentence between the two directions on demand, so the
        mirroring is visible: the text re-aligns, the interface chrome swaps
        sides, and the Latin identifiers stay in their own order inside the RTL
        line. It is a control, not an autoplay, because the reader is the person
        who decides what they want to compare.
      */}
      <DirectionDemo />

      <ul className="hp-lang__notes" data-reveal>
        <li>Arabic script is never letter-spaced: tracking breaks the cursive joins.</li>
        <li>Directional icons mirror; identifiers do not.</li>
        <li>Line height is raised for Arabic so diacritics are not clipped.</li>
      </ul>
    </div>
  </section>
);

/* ── Professional services ────────────────────────────────────────────────── */

const ROLES = [
  { name: "Translator", detail: "Translates into the target language, working against the termbase and memory." },
  { name: "Reviewer", detail: "Checks the target against the source and records a decision on each finding." },
  { name: "Subject-matter specialist", detail: "Reviews specialist terminology where a suitable specialist is available." },
  { name: "Project manager", detail: "Scopes the work, assigns roles and keeps schedule and handover on record." },
];

const JOURNEY = [
  { index: "01", name: "Inquiry", detail: "Source material, language pair and intended use." },
  { index: "02", name: "Scope & quotation", detail: "Volume, review level and specialist availability assessed." },
  { index: "03", name: "Agreement", detail: "Deliverable, timeline and terms confirmed before work starts." },
  { index: "04", name: "Translation & review", detail: "Language work with review against the agreed requirements." },
  { index: "05", name: "Delivery", detail: "The finished package, with the project record behind it." },
];

const MATERIALS = ["Legal", "Official", "Technical", "Engineering", "Medical", "Institutional"];

const Services: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section id="managed-services" className="hp-svc" aria-labelledby="hp-svc-title">
    <div className="vc-container">
      {/*
       * A dark inset on a paper ground, rather than another full-bleed navy band.
       * The page had four full-bleed dark sections separated by long light runs;
       * a contained panel is a different gesture, and it lets the services copy
       * sit on the strongest contrast on the page without breaking the paper
       * zone on either side of it.
       */}
      <div className="hp-svc__shell">
      <div className="hp-svc__head">
        <div data-reveal>
          <Eyebrow>Managed by TMU</Eyebrow>
          <Heading id="hp-svc-title">
            Language expertise, <em>thoughtfully managed.</em>
          </Heading>
        </div>
        <div className="hp-svc__aside" data-reveal>
          <p className="hp-lede">
            TMU is the operating unit behind every project: it scopes the material, staffs the team
            through the professional network, and reviews before delivery. The platform records the
            work; the people do it.
          </p>
          <ul className="hp-svc__materials">
            {MATERIALS.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
          <p className="hp-svc__materials-note">
            Subject areas addressed within translation work. Specialist and language-pair availability
            is confirmed for each project.
          </p>
        </div>
      </div>

      <ul className="hp-svc__grid" data-reveal-group>
        {SERVICES.map((service, i) => (
          <li key={service.slug} className="hp-svc__item" data-reveal>
            <span className="hp-svc__num" aria-hidden="true">{String(i + 1).padStart(2, "0")}</span>
            <h3 className="hp-svc__name">{service.title}</h3>
            <p className="hp-svc__copy">{service.short}</p>
            <PublicLink to="/services" onNavigate={onNavigate} className="hp-svc__link">
              Service detail <Arrow size={14} />
            </PublicLink>
          </li>
        ))}
      </ul>

      <p className="hp-svc__certified" data-reveal>
        <strong>On certified and official translation.</strong> Requirements, individual status,
        authority and receiving-body acceptance are jurisdiction-specific and are confirmed for each
        project. Nothing on this page constitutes a certification claim.
      </p>

      <div className="hp-svc__lower">
        <div className="hp-roles" data-reveal>
          <h3 className="hp-subhead">Who does the work</h3>
          <ul>
            {ROLES.map((role) => (
              <li key={role.name}>
                <strong>{role.name}</strong>
                <p>{role.detail}</p>
              </li>
            ))}
          </ul>
        </div>

        <div className="hp-journey" data-reveal>
          <h3 className="hp-subhead">How a project runs</h3>
          <ol>
            {JOURNEY.map((step) => (
              <li key={step.index}>
                <span className="hp-journey__index" aria-hidden="true">{step.index}</span>
                <strong>{step.name}</strong>
                <span className="hp-journey__detail">{step.detail}</span>
              </li>
            ))}
          </ol>
        </div>
      </div>

      <p className="hp-svc__availability" data-reveal>
        Service enquiries are not yet available through this website. No form is provided here, and no
        submission is collected.
      </p>
      </div>
    </div>
  </section>
);

/* ── Industries ───────────────────────────────────────────────────────────── */

const Industries: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section id="industries" className="hp-ind" aria-labelledby="hp-ind-title">
    <div className="vc-container">
      <div className="hp-ind__head" data-reveal>
        <Eyebrow>Where the work lands</Eyebrow>
        <Heading id="hp-ind-title">
          The sector changes <em>what the language has to do.</em>
        </Heading>
        <p className="hp-lede">
          An engineering manual and a court filing are not different lengths of the same task. Each
          sector below carries the constraint that shapes the work, and no customer relationship is
          implied by any of them.
        </p>
      </div>

      <div className="hp-ind__list" data-reveal-group>
        {INDUSTRIES.map((industry, i) => (
          <details key={industry.slug} className="hp-ind__item" data-reveal>
            <summary className="hp-ind__summary">
              <span className="hp-ind__index" aria-hidden="true">{String(i + 1).padStart(2, "0")}</span>
              <span className="hp-ind__name">{industry.title}</span>
              <span className="hp-ind__short">{industry.short}</span>
              <span className="hp-ind__chev" aria-hidden="true">
                <ChevronDown size={18} />
              </span>
            </summary>
            <div className="hp-ind__body">
              <div>
                <span className="hp-ind__label">The constraint</span>
                <p>{industry.challenge}</p>
              </div>
              <div>
                <span className="hp-ind__label">How the work is approached</span>
                <p>{industry.approach}</p>
              </div>
              <PublicLink to={`/industries/${industry.slug}`} onNavigate={onNavigate} className="hp-link">
                Explore this sector <Arrow size={15} />
              </PublicLink>
            </div>
          </details>
        ))}
      </div>
    </div>
  </section>
);

/* ── Institutional identity and operating model ───────────────────────────── */

const OperatingModel: React.FC = () => (
  <section id="foundation" className="hp-found" aria-labelledby="hp-found-title">
    <div className="vc-container">
      <div className="hp-found__head" data-reveal>
        <Eyebrow>Operating model</Eyebrow>
        <Heading id="hp-found-title">
          One institution, <em>three responsibilities.</em>
        </Heading>
      </div>

      <div className="hp-chain" data-meet>
        <div className="hp-chain__node" data-meet-side="left">
          <span className="hp-chain__tag">01 · Foundation</span>
          <h3 className="hp-chain__name">Afghan Notary Public</h3>
          <p className="hp-chain__detail">
            Provides the institutional context the language work is accountable to, and the standing
            under which official documents are handled.
          </p>
          <ul>
            <li>Institutional accountability</li>
            <li>Official document context</li>
          </ul>
        </div>
        <div className="hp-chain__node" data-meet-side="right">
          <span className="hp-chain__tag">02 · Services</span>
          <h3 className="hp-chain__name">Translation Management Unit</h3>
          <p className="hp-chain__detail">
            The operating unit: scopes a project against the material, assigns the roles that fit it,
            and reviews before anything is delivered.
          </p>
          <ul>
            <li>Scope and staffing</li>
            <li>Review and handover</li>
          </ul>
        </div>
        <div className="hp-chain__node" data-meet-side="right">
          <span className="hp-chain__tag">03 · Technology</span>
          <h3 className="hp-chain__name">VeritasCAT</h3>
          <p className="hp-chain__detail">
            The platform all of it runs on: one controlled pipeline from ingestion to delivery, with
            the evidence held against the project.
          </p>
          <ul>
            <li>Controlled production</li>
            <li>Recorded delivery evidence</li>
          </ul>
        </div>
      </div>

      <div className="hp-found__body" data-reveal>
        <p>
          The professional language network behind TMU is the capacity that makes managed projects
          possible. It is not a product feature, and no figure for it is published on this page: it is
          not a count of VeritasCAT users, of registered translators, or of verified or guaranteed
          available capacity.
        </p>
        <p>
          What the platform claims is what it can show — a pipeline, a review process, an evaluation
          record and a delivery record, all traceable to shipped code.
        </p>
      </div>
    </div>
  </section>
);

/* ── Resources ────────────────────────────────────────────────────────────── */

const RESOURCE_GROUPS = [
  {
    title: "Platform documentation",
    items: [
      { label: "CAT editor", to: "/features/cat-editor", note: "Segment grid, inline tags, revision handling." },
      { label: "Translation memory", to: "/features/translation-memory", note: "Leverage measured before work begins." },
      { label: "Terminology", to: "/features/terminology", note: "Per-locale concepts, enforced not suggested." },
      { label: "Linguistic quality", to: "/features/quality", note: "Versioned frameworks and adjudication." },
    ],
  },
  {
    title: "Technology and integration",
    items: [
      { label: "Workflow and delivery", to: "/features/workflow", note: "Stages, assignments, service level windows." },
      { label: "Delivery and reporting", to: "/features/delivery-reporting", note: "Stored snapshots and scheduled reports." },
      { label: "Integrations", to: "/integrations", note: "A credential-authenticated API and signed events." },
      { label: "Security", to: "/security", note: "The controls that exist, and the claims not made." },
    ],
  },
  {
    title: "Institutional and commercial",
    items: [
      { label: "About the institution", to: "/about", note: "ANP, TMU and the platform." },
      { label: "Commercial overview", to: "/commercial", note: "Software, services or both." },
      { label: "Managed project delivery", to: "/services/process", note: "From first requirement to handover." },
      { label: "Enterprise solutions", to: "/enterprise-solutions", note: "Technology and expertise together." },
    ],
  },
];

const Resources: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section id="resources" className="hp-res" aria-labelledby="hp-res-title">
    <div className="vc-container">
      <div className="hp-res__head" data-reveal>
        <Eyebrow>Documentation</Eyebrow>
        <Heading id="hp-res-title">
          Read the detail <em>before the conversation.</em>
        </Heading>
        <p className="hp-lede">
          There is no news desk here, and no articles published for the sake of a section. These are the
          product and institutional pages that actually exist.
        </p>
      </div>

      <div className="hp-res__grid" data-reveal-group>
        {RESOURCE_GROUPS.map((group) => (
          <div key={group.title} className="hp-res__group" data-reveal>
            <h3 className="hp-res__group-title">{group.title}</h3>
            <ul>
              {group.items.map((item) => (
                <li key={item.to}>
                  <PublicLink to={item.to} onNavigate={onNavigate} className="hp-res__link">
                    <span className="hp-res__label">{item.label}</span>
                    <span className="hp-res__note">{item.note}</span>
                    <ArrowUpRight size={15} aria-hidden="true" className="hp-res__arrow vc-icon-directional" />
                  </PublicLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  </section>
);

/* ── Closing band ─────────────────────────────────────────────────────────── */

/*
 * The close is the page's second-largest moment, so it gets its own composed
 * arrival rather than inheriting the generic reveal: the field, the rule above
 * the kicker and the two pathways settle against the scroll position, and the
 * third, lighter route follows the two primary ones.
 */
const Close: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => {
  const closeRef = React.useRef<HTMLElement>(null);
  React.useEffect(() => {
    const root = closeRef.current;
    if (!root) return;
    return setupScrollProgress(root);
  }, []);

  return (
  <section
    className="hp-close"
    data-surface="dark"
    data-ambient
    data-progress
    ref={closeRef}
    aria-labelledby="hp-close-title"
  >
    {/* No particle field. The close previously carried a decorative network
        wash; the brief rules that out and it carried no meaning. What is here
        instead is structural: a hairline rule system that echoes the workbench
        grid, so the page ends on the same geometry it opened with. */}
    <div className="hp-close__field" aria-hidden="true" />
    <div className="hp-close__inner">
      <div className="vc-container">
        <Eyebrow>A more considered way to work with language</Eyebrow>
        <h2 id="hp-close-title" className="hp-close__title">
          Technology for the work. <em>People for the judgement.</em>
        </h2>
        <p className="hp-close__lede">
          Whether the requirement is software, a managed project, or both considered together, the
          route starts in the same place: an accurate reading of what the material actually needs.
        </p>
        <div className="hp-close__actions">
          <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent vc-btn--lg">
            Explore the platform <Arrow />
          </PublicLink>
          <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark vc-btn--lg">
            Explore professional services <Arrow />
          </PublicLink>
          <PublicLink to="/enterprise-solutions" onNavigate={onNavigate} className="hp-close__link">
            Integrated enterprise solutions
            <ArrowUpRight size={15} aria-hidden="true" className="vc-icon-directional" />
          </PublicLink>
        </div>
      </div>
    </div>
  </section>
  );
};

/* ── Page ─────────────────────────────────────────────────────────────────── */

/** All paths resolve to existing public pages or in-page anchors; service intake is not live. */
export const HomePage: React.FC<Props> = ({ onNavigate }) => (
  <>
    <HeroSequence onNavigate={onNavigate} />
    <InstitutionalStrip />
    <Offerings onNavigate={onNavigate} />
    <Showcase />
    <Capabilities onNavigate={onNavigate} />
    <Workflow />
    <Quality />
    <Language />
    <Services onNavigate={onNavigate} />
    <Industries onNavigate={onNavigate} />
    <OperatingModel />
    <Resources onNavigate={onNavigate} />
    <Close onNavigate={onNavigate} />
  </>
);
