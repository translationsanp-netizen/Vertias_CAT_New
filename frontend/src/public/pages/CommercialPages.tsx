import React from "react";
import { ArrowRight, BookOpen, CheckCircle2, CircleDollarSign, Layers3, Scale, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { Breadcrumbs, PublicLink, Section } from "../PublicShell";
import {
  COMMERCIAL_LINES,
  COMPARISON_ROWS,
  CUSTOMER_LEVELS,
  INTEGRATED_COMPONENTS,
  INTEGRATED_SEQUENCE,
  NOT_PUBLISHED,
  PRICING_CONSIDERATIONS,
  QUOTATION_FACTORS,
  QUOTATION_SEQUENCE,
} from "../phase34content";

type Nav = (to: string) => void;
const Arrow = () => <ArrowRight size={17} aria-hidden="true" />;
const lineIcons = [Layers3, BookOpen, SlidersHorizontal];

const Hero: React.FC<{ eyebrow: string; title: React.ReactNode; lede: string; current: string; onNavigate: Nav; actions?: React.ReactNode }> = ({ eyebrow, title, lede, current, onNavigate, actions }) => (
  <div className="p34-hero">
    <div className="p34-hero__rule" aria-hidden="true" />
    <div className="vc-container">
      <Breadcrumbs trail={[{ label: "Home", to: "/home" }, { label: current }]} onNavigate={onNavigate} />
      <div className="p34-hero__layout">
        <div>
          <span className="p34-eyebrow">{eyebrow}</span>
          <h1>{title}</h1>
          <p className="p34-hero__lede">{lede}</p>
          <div className="p34-hero__actions">{actions ?? <><PublicLink to="/commercial" onNavigate={onNavigate} className="vc-btn vc-btn--accent">Compare the offerings <Arrow /></PublicLink><PublicLink to="/platform" onNavigate={onNavigate} className="p34-dark-link">Explore the platform <Arrow /></PublicLink></>}</div>
        </div>
        <div className="p34-hero__aside">
          <div className="p34-status">
            <span className="p34-status__label">Commercial status</span>
            <ul>
              <li><CheckCircle2 size={15} aria-hidden="true" /> Three offerings described</li>
              <li><CheckCircle2 size={15} aria-hidden="true" /> Scope assessed per requirement</li>
              <li className="is-muted"><span className="p34-dot" aria-hidden="true" /> Prices not published</li>
              <li className="is-muted"><span className="p34-dot" aria-hidden="true" /> Online inquiry not connected</li>
            </ul>
            <p>This page explains how engagement is structured. It does not accept orders, payments or project submissions.</p>
          </div>
        </div>
      </div>
    </div>
  </div>
);

const Kicker: React.FC<{ children: React.ReactNode }> = ({ children }) => <span className="vc-eyebrow">{children}</span>;

export const CommercialOverview: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <>
    <Hero
      eyebrow="Commercial overview"
      title={<>Three ways to work.<br /><em>One considered relationship.</em></>}
      lede="VeritasCAT is the product of the Translation Management Unit of Afghan Notary Public. An organisation can subscribe to the software, commission managed translation work, or bring the two together."
      current="Commercial"
      onNavigate={onNavigate}
    />

    <Section>
      <div className="p34-intro">
        <div><Kicker>Institutional foundation</Kicker><h2 className="p31-heading">One organisation.<br /><em>Three commercial instruments.</em></h2></div>
        <div className="p34-intro__copy">
          <p><strong>Afghan Notary Public (ANP)</strong> is the institutional foundation. Its <strong>Translation Management Unit (TMU)</strong> operates the professional language-services business and develops <strong>VeritasCAT</strong>, the technology platform it uses internally and offers to other organisations.</p>
          <p>These are related but distinct offerings. A software subscription is not a service contract, and managed project work is not included in a subscription. Any combined arrangement is defined in writing for that organisation.</p>
        </div>
      </div>
      <div className="p34-lines">
        {COMMERCIAL_LINES.map((line, i) => {
          const Icon = lineIcons[i];
          return (
            <article className="p34-line" key={line.id} data-line={line.id}>
              <div className="p34-line__head">
                <span className="p34-line__index">{line.index}</span>
                <span className="p34-line__label">{line.label}</span>
                <Icon size={24} aria-hidden="true" />
              </div>
              <h3>{line.title}</h3>
              <p className="p34-line__lede">{line.lede}</p>
              <dl className="p34-line__facts">
                <div><dt>Who it is for</dt><dd>{line.customer.slice(0, 2).join("; ")} and similar organisations.</dd></div>
                <div><dt>What the customer receives</dt><dd>{line.receives[0]}.</dd></div>
              </dl>
              <PublicLink to={line.primaryTo} onNavigate={onNavigate} className="p34-line__link">{line.primaryLabel} <Arrow /></PublicLink>
            </article>
          );
        })}
      </div>
      <p className="p34-small-note">Each offering has its own buyer, buying process, commercial instrument and delivery obligation. No particular contract structure is assumed.</p>
    </Section>

    <Section variant="subtle">
      <div className="p34-section-head">
        <div><Kicker>Side by side</Kicker><h2 className="p31-heading">What changes.<br /><em>What stays separate.</em></h2></div>
        <p>Structured comparison of the three offerings. Commercial terms are intentionally absent: no price, entitlement or service guarantee has been approved for publication.</p>
      </div>
      <div className="vc-table-wrap p34-table-wrap" tabIndex={0} role="region" aria-label="Comparison of the three offerings, scrollable">
        <table className="p34-table">
          <caption>Comparison of the three VeritasCAT commercial offerings</caption>
          <thead>
            <tr><th scope="col">Consideration</th><th scope="col">Software subscription</th><th scope="col">TMU managed services</th><th scope="col">Integrated enterprise</th></tr>
          </thead>
          <tbody>
            {COMPARISON_ROWS.map((row) => <tr key={row.label}><th scope="row">{row.label}</th><td>{row.software}</td><td>{row.managed}</td><td>{row.integrated}</td></tr>)}
          </tbody>
        </table>
      </div>
    </Section>

    {COMMERCIAL_LINES.map((line, i) => (
      <Section key={line.id} variant={i % 2 === 0 ? "default" : "subtle"} className="p34-line-detail">
        <div className="p34-detail">
          <div>
            <span className="p34-line__label p34-line__label--plain">{line.index} / {line.label}</span>
            <h2 className="p31-heading">{line.title}</h2>
            <p>{line.explanation}</p>
            <div className="p34-qualifier"><ShieldCheck size={20} aria-hidden="true" /><p>{line.note}</p></div>
            <PublicLink to={line.primaryTo} onNavigate={onNavigate} className="p31-card-link">{line.primaryLabel} <Arrow /></PublicLink>
          </div>
          <div className="p34-detail__grid">
            <div className="p34-panel">
              <span className="p34-overline">Intended customer</span>
              <ul>{line.customer.map((item) => <li key={item}><CheckCircle2 size={16} aria-hidden="true" />{item}</li>)}</ul>
            </div>
            <div className="p34-panel">
              <span className="p34-overline">What the customer receives</span>
              <ul>{line.receives.map((item) => <li key={item}><CheckCircle2 size={16} aria-hidden="true" />{item}</li>)}</ul>
            </div>
          </div>
        </div>
        <div className="p34-sequence">
          <span className="p34-overline">An outline engagement sequence</span>
          <ol>{line.sequence.map((step, index) => <li key={step.title}><span>{String(index + 1).padStart(2, "0")}</span><div><strong>{step.title}</strong><p>{step.text}</p></div></li>)}</ol>
          <p className="p34-small-note">An illustration of possible stages, not a commitment that every engagement follows this order.</p>
        </div>
      </Section>
    ))}

    <Section variant="navy">
      <div className="p34-next">
        <div><Kicker>Where to go next</Kicker><h2 className="p31-heading">Choose the path<br /><em>that fits the work.</em></h2></div>
        <div className="p34-next__links">
          <PublicLink to="/pricing" onNavigate={onNavigate} className="vc-btn vc-btn--accent">Pricing approach <Arrow /></PublicLink>
          <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark">Professional services <Arrow /></PublicLink>
          <PublicLink to="/enterprise-solutions" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark">Integrated solutions <Arrow /></PublicLink>
        </div>
      </div>
      <p className="p34-dark-note">Online inquiry, online subscription and payment are not connected on this website. No response time or availability commitment is implied by any link on these pages.</p>
    </Section>
  </>
);

export const PricingPage: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <>
    <Hero
      eyebrow="Pricing approach"
      title={<>Subscription software.<br /><em>Scoped to the organisation.</em></>}
      lede="VeritasCAT is commercially available through a subscription model. Scope is assessed against how an organisation actually works, so the commercial proposal follows the requirement."
      current="Pricing"
      onNavigate={onNavigate}
      actions={<><PublicLink to="/commercial" onNavigate={onNavigate} className="vc-btn vc-btn--accent">Commercial overview <Arrow /></PublicLink><PublicLink to="/platform" onNavigate={onNavigate} className="p34-dark-link">Review the platform <Arrow /></PublicLink></>}
    />

    <Section>
      <div className="p34-intro">
        <div><Kicker>The subscription model</Kicker><h2 className="p31-heading">Published structure.<br /><em>Unpublished prices.</em></h2></div>
        <div className="p34-intro__copy">
          <p>Subscription pricing for professional software is normally expressed through a combination of user scope and operating requirements. VeritasCAT is no different in principle, but its packaging has not yet been finalised.</p>
          <p>Rather than publish plausible-looking figures that would become commitments the organisation cannot yet support, this page explains what a proposal would be based on and what is still being decided.</p>
        </div>
      </div>
      <div className="p34-levels">
        {CUSTOMER_LEVELS.map((level, index) => (
          <div key={level.label} className="p34-level">
            <span className="p34-line__index">{String(index + 1).padStart(2, "0")} / LEVEL</span>
            <h3>{level.label}</h3>
            <p className="p34-level__audience">{level.audience}</p>
            <p>{level.consideration}</p>
            <p className="p34-level__unchanged">{level.unchanged}</p>
          </div>
        ))}
      </div>
      <p className="p34-small-note">These are pricing considerations, not approved plan names. No tier structure, seat definition or price has been published.</p>
    </Section>

    <Section variant="subtle">
      <div className="p34-section-head">
        <div><Kicker>What shapes a proposal</Kicker><h2 className="p31-heading">The requirement<br /><em>comes first.</em></h2></div>
        <p>An enterprise or institutional requirement may need a scoped commercial proposal rather than a standard subscription. These factors are the ones a scoping conversation would need to cover.</p>
      </div>
      <ul className="p34-factor-list">
        {PRICING_CONSIDERATIONS.map((item, index) => (
          <li key={item.title}><span className="p34-factor-list__index">{String(index + 1).padStart(2, "0")}</span><div><strong>{item.title}</strong><p>{item.text}</p></div></li>
        ))}
      </ul>
      <div className="p34-callout">
        <CircleDollarSign size={26} aria-hidden="true" />
        <div>
          <h3>Enterprise requirements are quoted, not listed</h3>
          <p>Where an organisation needs particular identity, integration, reporting or operating arrangements, the proposal is prepared for that requirement. Nothing on this page constitutes a quotation, an offer or a commitment to supply.</p>
        </div>
      </div>
    </Section>

    <Section>
      <div className="p34-split">
        <div>
          <Kicker>Not yet published</Kicker>
          <h2 className="p31-heading">What we are not<br /><em>going to invent.</em></h2>
          <p className="p34-split__lede">Publishing a number before the commercial model is decided would turn an open question into a public commitment. The following are therefore explicitly unpublished.</p>
          <div className="p34-qualifier"><ShieldCheck size={20} aria-hidden="true" /><p>There is no online purchase, payment, trial or subscription activation on this website. Availability, terms and eligibility are confirmed for each organisation.</p></div>
        </div>
        <ul className="p34-unpublished">{NOT_PUBLISHED.map((item) => <li key={item}><span aria-hidden="true">—</span>{item}</li>)}</ul>
      </div>
    </Section>

    <Section variant="subtle">
      <div className="p34-section-head">
        <div><Kicker>Separate instruments</Kicker><h2 className="p31-heading">Software and services<br /><em>are not the same bill.</em></h2></div>
        <p>A subscription covers platform access. Managed translation work is quoted as a project. An integrated engagement may combine both, but the components remain separately defined.</p>
      </div>
      <div className="p34-two-col">
        <div className="p34-panel p34-panel--raised">
          <Layers3 size={24} aria-hidden="true" />
          <h3>Software subscription</h3>
          <p>Access to the VeritasCAT platform for the agreed user and operating scope. The customer runs its own translation work.</p>
          <PublicLink to="/platform" onNavigate={onNavigate} className="p31-card-link">Explore the platform <Arrow /></PublicLink>
        </div>
        <div className="p34-panel p34-panel--raised">
          <BookOpen size={24} aria-hidden="true" />
          <h3>Managed project quotation</h3>
          <p>A quotation for defined translation or language work, scoped and agreed before delivery begins. The customer receives completed work.</p>
          <PublicLink to="/commercial" onNavigate={onNavigate} className="p31-card-link">See the managed journey <Arrow /></PublicLink>
        </div>
      </div>
      <div className="p34-inline-nav">
        <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--primary">Professional services <Arrow /></PublicLink>
        <PublicLink to="/services/process" onNavigate={onNavigate} className="p31-card-link">Review the project journey <Arrow /></PublicLink>
      </div>
    </Section>
  </>
);

export const QuotationJourney: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <>
    <div className="p34-journey-head">
      <div><Kicker>Commercial journey</Kicker><h2 className="p31-heading">From requirements<br /><em>to a defined quotation.</em></h2></div>
      <p>The commercial sequence for managed work, as distinct from the delivery workflow that follows agreement. No quotation can be requested through this website.</p>
    </div>
    <ol className="p34-flow">
      {QUOTATION_SEQUENCE.map((step) => (
        <li key={step.step}>
          <span className="p34-flow__step">{step.step}</span>
          <strong>{step.title}</strong>
          <p>{step.text}</p>
        </li>
      ))}
    </ol>
    <div className="p34-two-col p34-two-col--tight">
      <div className="p34-callout p34-callout--quiet">
        <Scale size={24} aria-hidden="true" />
        <div><h3>Certified and official work</h3><p>Requirements, individual status, authority and receiving-body acceptance are jurisdiction-specific. They must be confirmed for each document and destination before any commitment is made.</p><PublicLink to="/services/certified-official" onNavigate={onNavigate} className="p31-card-link">Read the service caveat <Arrow /></PublicLink></div>
      </div>
      <div className="p34-callout p34-callout--quiet">
        <ShieldCheck size={24} aria-hidden="true" />
        <div><h3>No quotation is generated here</h3><p>There is no price calculator, rate card, form or automated estimate. A quotation follows a scoped assessment and is provided through an approved channel once one is available.</p><PublicLink to="/services/inquiry" onNavigate={onNavigate} className="p31-card-link">Prepare project details <Arrow /></PublicLink></div>
      </div>
    </div>
  </>
);

export const QuotationFactors: React.FC = () => (
  <div className="p34-factors">
    {QUOTATION_FACTORS.map((item) => (
      <div key={item.factor} className="p34-factor">
        <strong>{item.factor}</strong>
        <p className="p34-factor__why">{item.why}</p>
        <p>{item.detail}</p>
      </div>
    ))}
  </div>
);

export const IntegratedJourney: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <>
    <div className="p34-section-head">
      <div><Kicker>What can be combined</Kicker><h2 className="p31-heading">Six components.<br /><em>Written responsibilities.</em></h2></div>
      <p>An integrated engagement may draw on these components. Which are in scope, and on what terms, is confirmed for each organisation.</p>
    </div>
    <div className="p34-components">
      {INTEGRATED_COMPONENTS.map((item, index) => (
        <div key={item.title} className="p34-component">
          <span className="p34-line__index">{String(index + 1).padStart(2, "0")}</span>
          <strong>{item.title}</strong>
          <p>{item.text}</p>
          {item.qualifier && <p className="p34-component__qualifier">{item.qualifier}</p>}
        </div>
      ))}
    </div>
    <div className="p34-flow-head">
      <Kicker>Enterprise sequence</Kicker>
      <h3 className="p34-subheading">From operating model to delivery</h3>
    </div>
    <ol className="p34-flow p34-flow--six">
      {INTEGRATED_SEQUENCE.map((step) => (
        <li key={step.step}>
          <span className="p34-flow__step">{step.step}</span>
          <strong>{step.title}</strong>
          <p>{step.text}</p>
        </li>
      ))}
    </ol>
    <div className="p34-split p34-split--bordered">
      <div>
        <h3 className="p34-subheading">Separate economics, one relationship</h3>
        <p>Platform access and managed delivery are costed differently because they are different things: a subscription for software use, and a project quotation for defined human work. An integrated engagement sets out both in writing, together with who is responsible for each part.</p>
        <p className="p34-small-note">The contracting entity, the balance between software and service revenue, and the channel position for LSP customers remain owner decisions. No combined structure is presented here as approved.</p>
      </div>
      <div className="p34-panel p34-panel--raised">
        <span className="p34-overline">Next information steps</span>
        <ul>
          <li><CheckCircle2 size={16} aria-hidden="true" /><PublicLink to="/commercial" onNavigate={onNavigate}>Compare the three offerings</PublicLink></li>
          <li><CheckCircle2 size={16} aria-hidden="true" /><PublicLink to="/pricing" onNavigate={onNavigate}>Read the pricing approach</PublicLink></li>
          <li><CheckCircle2 size={16} aria-hidden="true" /><PublicLink to="/services/process" onNavigate={onNavigate}>Review the managed project journey</PublicLink></li>
        </ul>
      </div>
    </div>
  </>
);
