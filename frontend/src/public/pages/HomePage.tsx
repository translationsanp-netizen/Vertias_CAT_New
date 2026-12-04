import React from "react";
import { ArrowDownRight, ArrowRight, BookOpen, Boxes, CircleDot, Globe2, Layers3, ShieldCheck, Workflow } from "lucide-react";
import { CatEditorPreview, QualityPreview } from "../ProductPreview";
import { PublicLink, Section } from "../PublicShell";

type Props = { onNavigate: (to: string) => void };

const Arrow = () => <ArrowRight size={17} aria-hidden="true" />;

/** The public homepage. All paths resolve to existing pages or sections; service intake is not live. */
export const HomePage: React.FC<Props> = ({ onNavigate }) => (
  <>
    <section className="vc-hero p31-hero" data-surface="dark">
      <div className="p31-hero__grid" aria-hidden="true" />
      <div className="vc-container p31-hero__inner">
        <div className="p31-hero__copy">
          <span className="p31-kicker"><span /> Technology & expertise, connected</span>
          <h1>Translation technology.<br /><em>Human expertise.</em><br />Complete solutions.</h1>
          <p className="p31-hero__lede">VeritasCAT is a CAT and translation management platform, bringing workflow technology together with access to TMU-managed professional language services.</p>
          <div className="vc-btn-row p31-hero__actions">
            <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent">Explore the platform <Arrow /></PublicLink>
            <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark">Explore professional services <Arrow /></PublicLink>
          </div>
          <a className="p31-inline-link" href="#integrated">Compare the three offerings <ArrowDownRight size={16} aria-hidden="true" /></a>
        </div>
        <div className="p31-hero__visual">
          <div className="p31-visual__top"><span>THE WORKSPACE</span><span>01 / PLATFORM</span></div>
          <CatEditorPreview />
          <div className="p31-visual__caption"><span>Technology for the work behind the words.</span><span>Illustrative interface ↗</span></div>
        </div>
      </div>
      <div className="vc-container p31-hero__bottom"><span>VERITASCAT / LANGUAGE OPERATIONS</span><a href="#offerings">Explore our approach <ArrowDownRight size={15} aria-hidden="true" /></a></div>
    </section>

    <Section id="offerings" className="p31-offerings">
      <div className="p31-intro">
        <div><span className="vc-eyebrow">A connected approach</span><h2 className="p31-heading">Different needs.<br /><em>One considered approach.</em></h2></div>
        <p>From the tools your team uses every day to professionally managed language projects, explore three distinct ways to work with us.</p>
        <PublicLink to="/commercial" onNavigate={onNavigate} className="p31-card-link">Read the commercial overview <Arrow /></PublicLink>
      </div>
      <div className="p31-offering-grid">
        <article className="p31-offering">
          <div className="p31-offering__top"><span>01 / TECHNOLOGY</span><Layers3 size={24} aria-hidden="true" /></div>
          <h3>VeritasCAT<br />Platform</h3><p>Subscription-based CAT and translation management software for translators, language service providers and organisations.</p>
          <PublicLink to="/platform" onNavigate={onNavigate} className="p31-card-link">Explore the platform <Arrow /></PublicLink>
        </article>
        <article className="p31-offering p31-offering--tint">
          <div className="p31-offering__top"><span>02 / SERVICES</span><Globe2 size={24} aria-hidden="true" /></div>
          <h3>Professional<br />Services</h3><p>Human translation and language projects coordinated by TMU through its professional network.</p>
          <PublicLink to="/services" onNavigate={onNavigate} className="p31-card-link">Explore services <Arrow /></PublicLink>
        </article>
        <article className="p31-offering p31-offering--navy" data-surface="dark">
          <div className="p31-offering__top"><span>03 / TOGETHER</span><Boxes size={24} aria-hidden="true" /></div>
          <h3>Integrated<br />Solutions</h3><p>Bring platform capabilities and managed professional services together around your organisation's needs.</p>
          <PublicLink to="/commercial" onNavigate={onNavigate} className="p31-card-link">Explore the approach <Arrow /></PublicLink>
        </article>
      </div>
    </Section>

    <Section variant="subtle" id="platform-showcase" className="p31-platform">
      <div className="p31-section-heading"><div><span className="vc-eyebrow">The VeritasCAT platform</span><h2 className="p31-heading">Built for the work<br /><em>behind the words.</em></h2></div><p>A connected workspace for translation teams, from the first segment to review and delivery.</p></div>
      <div className="p31-showcase">
        <div className="p31-showcase__content">
          <span className="p31-index">PLATFORM / 01</span>
          <h3>Bring your translation work into focus.</h3>
          <p>Work in a segment-based editor with translation memory and terminology resources alongside your project.</p>
          <ul className="p31-feature-list">
            <li><CircleDot size={17} aria-hidden="true" /><span>CAT editing and segment history</span></li>
            <li><CircleDot size={17} aria-hidden="true" /><span>Translation memory and terminology</span></li>
            <li><CircleDot size={17} aria-hidden="true" /><span>Review, quality evaluation and workflow</span></li>
          </ul>
          <PublicLink to="/platform" onNavigate={onNavigate} className="p31-card-link">Discover platform capabilities <Arrow /></PublicLink>
        </div>
        <div className="p31-showcase__visual"><CatEditorPreview note="Illustrative interface with synthetic data. Not a live product demo." /></div>
      </div>
      <div className="p31-platform-links">
        <PublicLink to="/features/cat-editor" onNavigate={onNavigate}><span>01</span> CAT editor <Arrow /></PublicLink>
        <PublicLink to="/features/translation-memory" onNavigate={onNavigate}><span>02</span> Translation memory <Arrow /></PublicLink>
        <PublicLink to="/features/quality" onNavigate={onNavigate}><span>03</span> Linguistic quality <Arrow /></PublicLink>
        <PublicLink to="/features/workflow" onNavigate={onNavigate}><span>04</span> Workflow & delivery <Arrow /></PublicLink>
      </div>
    </Section>

    <Section id="managed-services" className="p31-services">
      <div className="p31-services__layout">
        <div><span className="vc-eyebrow">TMU professional services</span><h2 className="p31-heading">Language expertise,<br /><em>thoughtfully managed.</em></h2></div>
        <div className="p31-services__copy"><p>TMU coordinates human translation projects through a professional network of linguists, subject-matter specialists, proofreaders and quality professionals.</p><p>Each engagement starts with understanding the scope. The applicable service and quotation are determined for the project; they are separate from platform subscription pricing.</p><span className="p31-service-note">Service enquiries are not yet available through this website.</span><PublicLink to="/services" onNavigate={onNavigate} className="p31-card-link">Explore professional services <Arrow /></PublicLink><PublicLink to="/pricing" onNavigate={onNavigate} className="p31-card-link p33-home-industry-link">Software pricing approach <Arrow /></PublicLink></div>
      </div>
      <div className="p31-journey" aria-label="Illustrative managed-services journey">
        {[
          ["01", "Inquiry"], ["02", "Scope & quotation"], ["03", "Agreement"], ["04", "Translation & review"], ["05", "Delivery"],
        ].map(([number, name]) => <div className="p31-journey__step" key={number}><span>{number}</span><strong>{name}</strong></div>)}
      </div>
    </Section>

    <Section variant="navy" id="integrated" className="p31-integrated">
      <div className="p31-integrated__layout"><div><span className="vc-eyebrow">Integrated enterprise solutions</span><h2 className="p31-heading">Technology and expertise,<br /><em>working together.</em></h2><p>For organisations needing both software and managed language support, VeritasCAT technology and TMU professional services can be considered together. The scope and commercial structure remain subject to agreement.</p><div className="vc-btn-row"><PublicLink to="/solutions/enterprise" onNavigate={onNavigate} className="vc-btn vc-btn--accent">Explore enterprise platform <Arrow /></PublicLink><PublicLink to="/enterprise-solutions" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark">Explore integrated solutions <Arrow /></PublicLink></div></div>
        <div className="p31-integrated__graphic" aria-hidden="true"><div className="p31-integrated__orbit p31-integrated__orbit--one"><Layers3 size={27} /><span>PLATFORM</span></div><div className="p31-integrated__orbit p31-integrated__orbit--two"><Globe2 size={27} /><span>SERVICES</span></div><div className="p31-integrated__center">VC</div><span className="p31-integrated__caption">CONNECTED BY PURPOSE</span></div>
      </div>
    </Section>

    <Section id="industries" className="p31-quality">
      <div className="p31-quality__layout"><div className="p31-quality__visual"><QualityPreview /></div><div><span className="vc-eyebrow">Industries & teams</span><h2 className="p31-heading">Clarity at every<br /><em>stage of work.</em></h2><p>Translation teams, agencies and institutional organisations have different needs. VeritasCAT supports structured review and quality evaluation, with a record of work that teams can consult.</p><div className="p31-quality__points"><span><ShieldCheck size={20} aria-hidden="true" /> Role-based access</span><span><Workflow size={20} aria-hidden="true" /> Workflow stages</span><span><BookOpen size={20} aria-hidden="true" /> Quality evaluation</span></div><PublicLink to="/features/quality" onNavigate={onNavigate} className="p31-card-link">Explore quality management <Arrow /></PublicLink><PublicLink to="/industries" onNavigate={onNavigate} className="p31-card-link p33-home-industry-link">Explore industries <Arrow /></PublicLink></div></div>
    </Section>

    <Section className="p31-foundation">
      <div className="p31-foundation__layout"><div><span className="vc-eyebrow">Our foundation</span><h2 className="p31-heading">Grounded in language.<br /><em>Built for what's next.</em></h2></div><div><p>VeritasCAT is the technology platform developed by the Translation Management Unit of Afghan Notary Public. ANP is the institutional foundation; TMU is the operating language-services unit.</p><p>TMU's professional network supports managed-services delivery — it is not a count of VeritasCAT users.</p><PublicLink to="/about" onNavigate={onNavigate} className="p31-card-link">About VeritasCAT <Arrow /></PublicLink></div></div>
    </Section>

    <Section className="p31-close"><div className="vc-cta p31-close__box" data-surface="dark"><div><span className="vc-eyebrow">Start with what you need</span><h2 className="p31-heading">A more considered way<br /><em>to work with language.</em></h2><p>Explore the platform or learn how TMU's professional services are structured.</p></div><div className="p31-close__actions"><PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent">Explore the platform <Arrow /></PublicLink><PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark">Explore services <Arrow /></PublicLink></div></div></Section>
  </>
);
