import React from "react";
import { ArrowRight, ArrowUpRight, CircleDot } from "lucide-react";
import { CatEditorPreview, IntegrationPreview, PreviewFrame, WorkflowPreview } from "../ProductPreview";
import { DeliveryRecord, EvidenceDocument, QaFinding, ReviewStages, SYNTHETIC_NOTE } from "../Evidence";
import { PublicLink, Section } from "../PublicShell";
import { INDUSTRIES } from "../phase33content";

type Props = { onNavigate: (to: string) => void };

/**
 * The public homepage.
 *
 * Phase 36.3 rebuilt this page around one argument rather than eight interchangeable bands: a translation is a
 * controlled process, and a controlled process leaves a record. Everything below is either evidence of that record
 * (the workspace, the workflow ledger, the quality findings, the delivery record) or the institution that stands
 * behind it (TMU, ANP, the professional network).
 *
 * Three rules are structural, not cosmetic:
 *
 *  1. **Nothing here claims a capability the merged code does not have.** Every product sentence maps to a
 *     `PLATFORM_CAPABILITIES` entry in `content.ts`; every interface is a labelled illustration with synthetic
 *     data; no customer, benchmark, certification, statistic or performance improvement appears.
 *  2. **The composition varies by beat.** An editorial hero with a layered record; an offering ledger (rows, not
 *     three equal cards); a dark product stage; a process ledger; a paper-ground evidence spread; a script
 *     specimen; an editorial services spread; an industry index with an enterprise aside; an institutional chain;
 *     a full-bleed closing band. No section repeats the previous section's shape.
 *  3. **Motion is inherited, never invented here.** `data-reveal`, `data-settle`, `data-sweep`, `data-meet` and
 *     `data-ambient` are the Phase 36.2 primitives. Content is visible without them; see `motion.ts`.
 *
 * Routes: every link resolves to an existing public page or an anchor on this one. Service intake is still not
 * live, and the page says so exactly once, in the services section.
 */

const Arrow: React.FC<{ size?: number }> = ({ size = 17 }) => (
  <ArrowRight size={size} aria-hidden="true" className="vc-icon-directional" />
);

/** A section heading with the editorial clause in Newsreader italic. */
const Heading: React.FC<{ children: React.ReactNode; className?: string }> = ({ children, className }) => (
  <h2 className={className ? `hp-h2 ${className}` : "hp-h2"}>{children}</h2>
);

const Eyebrow: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="hp-eyebrow">{children}</div>
);

/** The three offerings. Rows in a ledger, deliberately not three equal cards. */
const OFFERINGS = [
  {
    index: "01",
    title: <>VeritasCAT <em>Platform</em></>,
    body: "Subscription-based CAT and translation management software for translators, language service providers and organisations.",
    meta: "Editor · Memory · Quality · Delivery",
    to: "/platform",
    cta: "Explore the platform",
    ink: false,
  },
  {
    index: "02",
    title: <>Professional <em>Services</em></>,
    body: "Human translation and language projects coordinated by TMU through its professional network.",
    meta: "Scope · Review · Delivery",
    to: "/services",
    cta: "Explore professional services",
    ink: false,
  },
  {
    index: "03",
    title: <>Integrated <em>Solutions</em></>,
    body: "Platform capabilities and managed professional services considered together, around the organisation's own requirements. Scope and commercial structure remain subject to agreement.",
    meta: "Technology + expertise",
    to: "/enterprise-solutions",
    cta: "Explore integrated solutions",
    ink: true,
  },
];

/**
 * The hero's compact workspace.
 *
 * The full `CatEditorPreview` is ~700px tall, which would push the hero past the
 * first screen and leave the copy column half empty. This is the same interface
 * reduced to what the hero has to prove — one segment pair, its status, its
 * revision and its memory match — drawn in the exported `PreviewFrame` so it
 * keeps the illustration badge and the synthetic-data note. It is a reduction of
 * a real screen, not a mock of a different product.
 */
const HeroWorkspace: React.FC = () => (
  <PreviewFrame label="manual_pump_v4.docx · fr-FR" note="Illustrative interface with synthetic data.">
    <div className="hp-hw">
      <div className="hp-hw__bar">
        <span>SEGMENT 042 / 1,204</span>
        <span>REV 3</span>
      </div>
      <div className="hp-hw__seg">
        <div className="hp-hw__meta">
          <span className="hp-hw__index">042</span>
          <span className="hp-chip hp-chip--attention">Needs review</span>
          <span className="hp-chip">84% match</span>
        </div>
        <p className="hp-hw__source">Replace the filter housing if the seal is compressed or discoloured.</p>
        <p className="hp-hw__target">Remplacez le boîtier du filtre si le joint est comprimé ou décoloré.</p>
        <div className="hp-hw__terms">
          <span>seal → joint</span>
          <span>housing → boîtier</span>
        </div>
      </div>
      <div className="hp-hw__foot">
        <span>TM leverage</span>
        <strong>38%</strong>
        <span className="hp-hw__sep" aria-hidden="true" />
        <span>Confirmed</span>
        <strong>61%</strong>
        <span className="hp-hw__sep" aria-hidden="true" />
        <span>QA flags</span>
        <strong>3</strong>
      </div>
    </div>
  </PreviewFrame>
);

/** What the platform is, in four ruled facts — the hero's footer rather than a third paragraph. */
const SPEC = [
  { term: "CAT and translation management", detail: "One system, from ingestion to delivery." },
  { term: "SSO, SCIM and MFA", detail: "Organisation identity in a role-scoped model." },
  { term: "API and signed webhooks", detail: "Scoped credentials, idempotent writes." },
  { term: "TMU professional network", detail: "Managed language services behind the platform." },
];

/** The capabilities the product stage names. Each `to` is an existing public route. */
const CAPABILITIES = [
  { to: "/platform", label: "Translation production", detail: "Ingestion to round-trip reconstruction" },
  { to: "/features/quality", label: "Linguistic quality", detail: "Versioned frameworks and adjudication" },
  { to: "/features/workflow", label: "Workflow and delivery", detail: "Stages, assignments, service levels" },
  { to: "/features/delivery-reporting", label: "Reporting", detail: "Stored snapshots and scheduled reports" },
  { to: "/security", label: "Identity and access", detail: "Roles, SSO, SCIM and MFA policy" },
  { to: "/integrations", label: "API and webhooks", detail: "Scoped credentials, signed events" },
];

/** The recorded state of each production stage. Labels are the platform's own vocabulary. */
const PROCESS = [
  { index: "01", name: "Preparation", detail: "Files ingested and segmented, then leverage measured against translation memory before work begins.", state: "Recorded" },
  { index: "02", name: "Translation", detail: "Segment statuses and revision numbers, with inline tags and termbase terminology kept in view.", state: "Recorded" },
  { index: "03", name: "Review", detail: "Reviewer assignment, review decisions and the findings those decisions produced.", state: "Reviewed" },
  { index: "04", name: "Quality", detail: "Evaluation against a versioned framework, with two-sided adjudication recorded rather than overwritten.", state: "Adjudicated" },
  { index: "05", name: "Delivery", detail: "The package assembled, handover to the client role, and service-level windows tracked with escalations.", state: "Delivered" },
];

const FINDINGS = [
  { id: "S-118", severity: "major" as const, category: "Terminology", detail: "An approved termbase term was rendered with a synonym.", status: "Adjudicated" as const },
  { id: "S-204", severity: "critical" as const, category: "Accuracy", detail: "A unit was omitted from a safety instruction, changing the meaning.", status: "Resolved" as const },
  { id: "S-247", severity: "minor" as const, category: "Style", detail: "Register inconsistent with the approved style guide.", status: "Resolved" as const },
];

const ROLES = [
  { name: "Translator", detail: "Translates into the target language, working against the termbase and memory." },
  { name: "Reviewer", detail: "Reviews the target against the source and records a decision on each finding." },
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

/** The public homepage. All paths resolve to existing pages or in-page anchors; service intake is not live. */
export const HomePage: React.FC<Props> = ({ onNavigate }) => (
  <>
    {/* ── 1. Hero ────────────────────────────────────────────────────────────
        Two rows, not two columns. The headline takes the full measure and the
        copy sits under its leading edge, so the eye reads a title, then a
        staircase: text, record, workspace. The stage is two objects — the
        record a project leaves, and the workspace that produces it. */}
    <section className="vc-hero hp-hero" data-surface="dark" data-ambient>
      <div className="hp-hero__grid" aria-hidden="true" />
      <div className="hp-hero__glow vc-ambient-glow" aria-hidden="true" />
      <div className="vc-container hp-hero__inner">
        <div className="hp-hero__top">
          <div className="hp-hero__kicker">
            <span className="hp-hero__rule" aria-hidden="true" />
            Translation Management Unit · Afghan Notary Public
          </div>
          <h1 className="hp-hero__title">
            Translation technology.
            <br />
            <em className="hp-hero__line--em">Human expertise.</em>
            <br />
            Complete solutions.
          </h1>
        </div>

        <div className="hp-hero__row">
          <div className="hp-hero__copy">
            <p className="hp-hero__lede">
              A CAT and translation management platform for controlled production, and the professional language
              services behind it. One institution, three ways to work.
            </p>
            <div className="vc-btn-row hp-hero__actions">
              <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent">
                Explore the platform <Arrow />
              </PublicLink>
              <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark">
                Explore professional services <Arrow />
              </PublicLink>
            </div>
            <div className="hp-hero__routes">
              <PublicLink to="/enterprise-solutions" onNavigate={onNavigate} className="hp-hero__route">
                Integrated enterprise solutions
                <ArrowUpRight size={15} aria-hidden="true" className="vc-icon-directional" />
              </PublicLink>
              <a className="p31-inline-link" href="#offerings">
                Compare the three offerings
                <Arrow size={15} />
              </a>
            </div>
          </div>

          <div className="hp-hero__stage">
            <div className="hp-hero__layer hp-hero__layer--record" data-settle>
              <DeliveryRecord
                reference="PRJ-0417"
                titleLevel="h2"
                steps={[
                  { index: "01", label: "Scope and quotation agreed", state: "agreed" },
                  { index: "02", label: "Translation and revision", state: "reviewed" },
                  { index: "03", label: "Linguistic quality evaluated", state: "adjudicated" },
                  { index: "04", label: "Package delivered", state: "signed" },
                ]}
              />
            </div>
            <div className="hp-hero__layer hp-hero__layer--product" data-sweep>
              <HeroWorkspace />
            </div>
            <p className="hp-hero__stage-note">
              Layered illustration — the workspace, and the record it produces.
            </p>
          </div>
        </div>
      </div>

      <div className="vc-container">
        <dl className="hp-hero__spec">
          {SPEC.map((item) => (
            <div key={item.term}>
              <dt>{item.term}</dt>
              <dd>{item.detail}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>

    {/* ── 2. Three offerings ─────────────────────────────────────────────────
        A ledger of rows. The integrated route is inverted to mark it as the
        combined path; it is not a third identical card. */}
    <Section id="offerings" className="hp-offers hp-sect">
      <div className="hp-offers__head">
        <div>
          <Eyebrow>Three ways to work</Eyebrow>
          <Heading className="hp-h2--wide">
            Different needs. <em>One considered approach.</em>
          </Heading>
        </div>
        <div className="hp-offers__intro">
          <p>
            From the tools a team uses every day to professionally managed projects, there are three distinct ways
            to work with VeritasCAT. Each is documented separately, and none of them requires the others.
          </p>
          <PublicLink to="/commercial" onNavigate={onNavigate} className="hp-link">
            Read the commercial overview <Arrow size={15} />
          </PublicLink>
        </div>
      </div>

      <ol className="hp-offers__list">
        {OFFERINGS.map((offer) => (
          <li
            key={offer.index}
            className={
              offer.ink ? "hp-offer hp-offer--ink p31-offering--navy" : "hp-offer"
            }
            {...(offer.ink ? { "data-surface": "dark" as const } : {})}
          >
            <span className="hp-offer__index">{offer.index}</span>
            <div className="hp-offer__body">
              <h3>{offer.title}</h3>
              <p>{offer.body}</p>
            </div>
            <div className="hp-offer__meta">{offer.meta}</div>
            <PublicLink to={offer.to} onNavigate={onNavigate} className="hp-offer__link">
              {offer.cta} <Arrow size={16} />
            </PublicLink>
          </li>
        ))}
      </ol>
    </Section>

    {/* ── 3. Product stage ───────────────────────────────────────────────────
        The one dark band in the middle of the page. The interface is the largest
        object on the site, and three annotations name the parts a buyer is
        actually evaluating. */}
    <Section variant="navy" id="platform-showcase" className="hp-show hp-sect">
      <div className="hp-show__head">
        <div>
          <Eyebrow>The workspace</Eyebrow>
          <Heading>
            Built for the work <em>behind the words.</em>
          </Heading>
          <p className="hp-lede hp-show__lede">
            One controlled workspace from the first segment to review and delivery. What follows is an illustration
            of the interface, drawn with synthetic data.
          </p>
        </div>
        <ol className="hp-show__annotations">
          <li>
            <span className="hp-show__num" aria-hidden="true">01</span>
            <div>
              <PublicLink to="/features/translation-memory" onNavigate={onNavigate} className="hp-ink-link">
                Memory leverage is measured before translation begins
              </PublicLink>
              <p>Reuse is reported for the document, not guessed afterwards.</p>
            </div>
          </li>
          <li>
            <span className="hp-show__num" aria-hidden="true">02</span>
            <div>
              <PublicLink to="/features/cat-editor" onNavigate={onNavigate} className="hp-ink-link">
                Every segment carries its status and revision
              </PublicLink>
              <p>A stale write is rejected rather than quietly overwriting a colleague.</p>
            </div>
          </li>
          <li>
            <span className="hp-show__num" aria-hidden="true">03</span>
            <div>
              <PublicLink to="/features/terminology" onNavigate={onNavigate} className="hp-ink-link">
                Terminology comes from a managed termbase
              </PublicLink>
              <p>Concepts carry per-locale terms, so terminology can be enforced, not suggested.</p>
            </div>
          </li>
        </ol>
      </div>

      <div className="hp-show__frame">
        <div className="hp-show__plate" aria-hidden="true" />
        <div className="hp-show__product">
          <CatEditorPreview note="Illustrative interface with synthetic data. Not a live product demo." />
        </div>
      </div>

      <div className="hp-show__caps">
        {CAPABILITIES.map((cap) => (
          <PublicLink key={cap.to} to={cap.to} onNavigate={onNavigate} className="hp-cap">
            <span className="hp-cap__label">{cap.label}</span>
            <span className="hp-cap__detail">{cap.detail}</span>
            <Arrow size={14} />
          </PublicLink>
        ))}
      </div>
    </Section>

    {/* ── 4. Process ledger ──────────────────────────────────────────────────
        A ledger, not a stepper: each stage is a row with the artefact it leaves. */}
    <Section id="workflow" className="hp-proc hp-sect">
      <div className="hp-proc__grid">
        <div className="hp-proc__copy">
          <Eyebrow>How work moves</Eyebrow>
          <Heading>
            Every stage <em>leaves a record.</em>
          </Heading>
          <p className="hp-lede">
            Workflow templates and instances, stage transitions, assignments and handover are recorded against the
            project. Nothing depends on someone remembering what was agreed.
          </p>
          <PublicLink to="/features/workflow" onNavigate={onNavigate} className="hp-link">
            Workflow, approvals and delivery <Arrow size={15} />
          </PublicLink>
        </div>
        <div className="hp-proc__visual" data-reveal>
          <WorkflowPreview />
        </div>
      </div>

      <ol className="hp-steps" data-reveal-group>
        {PROCESS.map((stage) => (
          <li key={stage.index} data-reveal>
            <span className="hp-steps__index">{stage.index}</span>
            <span className="hp-steps__name">{stage.name}</span>
            <span className="hp-steps__detail">{stage.detail}</span>
            <span className={`hp-state hp-state--${stage.state.toLowerCase()}`}>{stage.state}</span>
          </li>
        ))}
      </ol>
    </Section>

    {/* ── 5. Quality, on paper ───────────────────────────────────────────────
        The page changes ground here: warm paper, a document, and the findings
        a reviewer recorded against it. */}
    <Section id="quality" className="hp-qual hp-sect">
      <div className="hp-qual__grid">
        <div className="hp-qual__objects">
          <div data-reveal>
            <EvidenceDocument
              title="manual_pump_v4.docx · fr-FR"
              revision="Revision 3"
              segments={[
                { index: "041", text: "Les opérateurs doivent vérifier l'étape de calibrage 12 avant le démarrage." },
                { index: "042", text: "Remplacez le boîtier du filtre si le joint est comprimé ou décoloré.", highlight: true },
                { index: "043", text: "Serrez les boulons à 45 Nm dans l'ordre indiqué à la figure 3." },
              ]}
            />
          </div>
          <div className="hp-qual__findings" data-reveal>
            <div className="hp-qual__findings-head">
              <span>Findings</span>
              <span>Illustrative</span>
            </div>
            <ul>
              {FINDINGS.map((finding) => (
                <QaFinding key={finding.id} finding={finding} />
              ))}
            </ul>
            <p className="hp-note">{SYNTHETIC_NOTE}</p>
          </div>
        </div>
        <div className="hp-qual__copy">
          <Eyebrow>Linguistic quality</Eyebrow>
          <Heading>
            Quality that is <em>evaluated, not asserted.</em>
          </Heading>
          <p className="hp-lede">
            Versioned MQM-style frameworks, scoring profiles and document-level evaluation, with review decisions and
            two-sided adjudication that record the merged outcome rather than overwriting a reviewer.
          </p>
          <ReviewStages
            stages={["Preparation", "Translation", "Review", "Quality", "Delivery"]}
            current={3}
            label="Illustrative project stages"
          />
          <p className="hp-qual__caveat">
            An evaluation record is evidence of the process behind a translation. It is not a certification, and
            nothing on this page is an independent verification.
          </p>
          <div className="hp-qual__links">
            <PublicLink to="/features/quality" onNavigate={onNavigate} className="hp-link">
              Explore quality management <Arrow size={15} />
            </PublicLink>
            <PublicLink to="/security" onNavigate={onNavigate} className="hp-link hp-link--quiet">
              How access is governed <Arrow size={15} />
            </PublicLink>
          </div>
        </div>
      </div>
    </Section>

    {/* ── 6. Script and direction ────────────────────────────────────────────
        A real specimen, not an alignment claim. Each row carries its own `lang`
        and `dir`; the Latin product name inside the Persian sentence is
        isolated so punctuation cannot reorder around it. */}
    <Section id="language" className="hp-lang hp-sect">
      <div className="hp-lang__grid">
        <div className="hp-lang__copy">
          <Eyebrow>Right-to-left, end to end</Eyebrow>
          <Heading>
            Script is part of <em>the specification.</em>
          </Heading>
          <p className="hp-lede">
            Source and target are handled separately, including right-to-left scripts. Arabic-script text is never
            letter-spaced, line height is increased for its diacritics, and identifiers stay left-to-right inside a
            right-to-left sentence.
          </p>
          <ul className="hp-lang__notes">
            <li><CircleDot size={14} aria-hidden="true" /> Per-locale terms in the termbase</li>
            <li><CircleDot size={14} aria-hidden="true" /> Direction set per source and target</li>
            <li><CircleDot size={14} aria-hidden="true" /> Isolated identifiers and file names</li>
          </ul>
          <PublicLink to="/features/cat-editor" onNavigate={onNavigate} className="hp-link">
            How the editor handles direction <Arrow size={15} />
          </PublicLink>
        </div>
        <div className="hp-specimen" data-reveal>
          <div className="hp-specimen__bar">
            <span>Segment 041 · direction specimen</span>
            <span>Illustration</span>
          </div>
          <div className="hp-specimen__row">
            <span className="hp-specimen__lang">English · source</span>
            <p className="hp-specimen__text" lang="en" dir="ltr">
              Verify calibration step 12 before start-up.
            </p>
          </div>
          <div className="hp-specimen__row">
            <span className="hp-specimen__lang" lang="fa" dir="rtl">دری · target</span>
            <p className="hp-specimen__text" lang="fa-AF" dir="rtl">
              پیش از راه‌اندازی، مرحله ۱۲ کالیبراسیون را بررسی کنید.
            </p>
          </div>
          <div className="hp-specimen__row">
            <span className="hp-specimen__lang" lang="ps" dir="rtl">پښتو · target</span>
            <p className="hp-specimen__text" lang="ps" dir="rtl">
              له پیل کولو دمخه، د کالیبریشن ۱۲ ګام وګورئ.
            </p>
          </div>
          <div className="hp-specimen__row">
            <span className="hp-specimen__lang">Mixed script</span>
            <p className="hp-specimen__text" lang="fa-AF" dir="rtl">
              <bdi dir="ltr">VeritasCAT</bdi> یک سامانه مدیریت ترجمه است.
            </p>
          </div>
          <p className="hp-specimen__note">
            Illustrative interface strings, not translation output. No translation quality is claimed for them.
          </p>
        </div>
      </div>
    </Section>

    {/* ── 7. Professional expertise ─────────────────────────────────────────── */}
    <Section id="managed-services" className="hp-svc hp-sect">
      <div className="hp-svc__head">
        <div>
          <Eyebrow>TMU professional services</Eyebrow>
          <Heading>
            Language expertise, <em>thoughtfully managed.</em>
          </Heading>
        </div>
        <div className="hp-svc__head-copy">
          <p>
            TMU coordinates human translation projects through a professional network of linguists, subject-matter
            specialists, proofreaders and quality professionals. Each engagement starts with the scope; the service
            and quotation are determined for the project and are separate from platform subscription pricing.
          </p>
          <div className="hp-svc__links">
            <PublicLink to="/services" onNavigate={onNavigate} className="hp-link">
              Explore professional services <Arrow size={15} />
            </PublicLink>
            <PublicLink to="/pricing" onNavigate={onNavigate} className="hp-link hp-link--quiet">
              Software pricing approach <Arrow size={15} />
            </PublicLink>
          </div>
        </div>
      </div>

      <div className="hp-svc__grid">
        <div className="hp-svc__roles">
          <div className="hp-svc__label">Who does the work</div>
          <div className="hp-roles" data-reveal-group>
            {ROLES.map((role, index) => (
              <div className="hp-role" key={role.name} data-reveal>
                <span className="hp-role__index" aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>
                <strong>{role.name}</strong>
                <p>{role.detail}</p>
              </div>
            ))}
          </div>
        </div>
        <div className="hp-svc__journey">
          <div className="hp-svc__label">How an engagement is structured</div>
          <ol className="hp-journey" data-reveal-group>
            {JOURNEY.map((step) => (
              <li key={step.index} data-reveal>
                <span className="hp-journey__index">{step.index}</span>
                <strong>{step.name}</strong>
                <span className="hp-journey__detail">{step.detail}</span>
              </li>
            ))}
          </ol>
          <p className="hp-svc__availability">Service enquiries are not yet available through this website.</p>
          <PublicLink to="/services/inquiry" onNavigate={onNavigate} className="hp-link">
            What an inquiry would include <Arrow size={15} />
          </PublicLink>
        </div>
      </div>
    </Section>

    {/* ── 8. Industries and the enterprise route ──────────────────────────── */}
    <Section id="industries" className="hp-ind hp-sect">
      <div className="hp-ind__head">
        <div>
          <Eyebrow>Industries and teams</Eyebrow>
          <Heading>
            Where the work <em>lands.</em>
          </Heading>
        </div>
        <p className="hp-lede">
          Translation teams, agencies and institutional organisations work differently. The platform supports
          structured review and quality evaluation; specialist language work depends on the specialists available for
          the subject and the language pair.
        </p>
      </div>

      <div className="hp-ind__grid">
        <ol className="hp-ind__list" data-reveal-group>
          {INDUSTRIES.map((industry, index) => (
            <li key={industry.slug} data-reveal>
              <PublicLink to={`/industries/${industry.slug}`} onNavigate={onNavigate} className="hp-ind__link">
                <span className="hp-ind__index" aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>
                <span className="hp-ind__name">{industry.title}</span>
                <span className="hp-ind__short">{industry.short}</span>
                <Arrow size={14} />
              </PublicLink>
            </li>
          ))}
        </ol>

        <aside className="hp-ent" id="integrated" aria-labelledby="hp-ent-title">
          <div className="hp-ent__copy">
            <Eyebrow>For enterprise</Eyebrow>
            <h3 id="hp-ent-title">When software and language work have to be considered together.</h3>
            <p>
              Integrated solutions place platform capabilities and TMU-managed services in one arrangement. The scope
              and commercial structure are agreed per organisation; nothing here is a published package, service
              level or commitment.
            </p>
            <div className="hp-ent__links">
              <PublicLink to="/solutions/enterprise" onNavigate={onNavigate} className="hp-link">
                Enterprise platform <Arrow size={15} />
              </PublicLink>
              <PublicLink to="/enterprise-solutions" onNavigate={onNavigate} className="hp-link">
                Integrated solutions <Arrow size={15} />
              </PublicLink>
              <PublicLink to="/solutions/lsp" onNavigate={onNavigate} className="hp-link hp-link--quiet">
                For language service providers <Arrow size={15} />
              </PublicLink>
            </div>
          </div>
          <div className="hp-ent__visual" data-reveal>
            <IntegrationPreview />
          </div>
        </aside>
      </div>
    </Section>

    {/* ── 9. Institutional foundation ───────────────────────────────────────── */}
    <Section id="foundation" className="hp-found hp-sect">
      <div className="hp-found__head">
        <Eyebrow>Our foundation</Eyebrow>
        <Heading>
          One institution, <em>three responsibilities.</em>
        </Heading>
      </div>

      <div className="hp-chain" data-meet>
        <div className="hp-chain__node" data-meet-side="left" data-reveal>
          <span className="hp-chain__index">01</span>
          <strong>Afghan Notary Public</strong>
          <p>The institutional foundation.</p>
        </div>
        <div className="hp-chain__node" data-reveal>
          <span className="hp-chain__index">02</span>
          <strong>Translation Management Unit</strong>
          <p>The operating language-services unit.</p>
        </div>
        <div className="hp-chain__node" data-meet-side="right" data-reveal>
          <span className="hp-chain__index">03</span>
          <strong>VeritasCAT</strong>
          <p>The technology platform developed by TMU.</p>
        </div>
      </div>

      <div className="hp-found__body">
        <p>
          VeritasCAT is the technology platform developed by the Translation Management Unit of Afghan Notary Public.
          ANP is the institutional foundation; TMU is the operating language-services unit.
        </p>
        <p>
          TMU&rsquo;s professional network supports managed-services delivery — it is not a count of VeritasCAT users,
          and no figure for it is published on this page.
        </p>
        <div className="hp-found__links">
          <PublicLink to="/about" onNavigate={onNavigate} className="hp-link">
            About VeritasCAT <Arrow size={15} />
          </PublicLink>
          <PublicLink to="/contact" onNavigate={onNavigate} className="hp-link hp-link--quiet">
            Contact <Arrow size={15} />
          </PublicLink>
        </div>
      </div>
    </Section>

    {/* ── 10. Closing band ─────────────────────────────────────────────────── */}
    <section className="hp-close">
      <div className="vc-container">
        <div className="vc-cta hp-close__inner" data-surface="dark">
          <div>
            <Eyebrow>Start with what you need</Eyebrow>
            <Heading>
              A more considered way <em>to work with language.</em>
            </Heading>
            <p className="hp-close__lede">
              Two ways in: read how the platform works, or read how TMU&rsquo;s professional services are structured.
              The commercial overview compares all three.
            </p>
          </div>
          <div className="hp-close__actions">
            <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent">
              Explore the platform <Arrow />
            </PublicLink>
            <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark">
              Explore professional services <Arrow />
            </PublicLink>
            <PublicLink to="/commercial" onNavigate={onNavigate} className="hp-close__link">
              Compare the three offerings <Arrow size={15} />
            </PublicLink>
          </div>
        </div>
      </div>
    </section>
  </>
);
