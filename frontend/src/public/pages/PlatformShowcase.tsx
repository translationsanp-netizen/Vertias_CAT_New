import React from "react";
import { ArrowDownRight, ArrowRight, BookOpen, Boxes, CheckCircle2, FileCheck2, Globe2, KeyRound, Layers3, ListChecks, Network, ShieldCheck, Workflow } from "lucide-react";
import { CatEditorPreview, QualityPreview, WorkflowPreview } from "../ProductPreview";
import { Breadcrumbs, PublicLink, Section } from "../PublicShell";

type Nav = (to: string) => void;

const capabilities = [
  { id: "workspace", number: "01", icon: Layers3, label: "Translation workspace", title: "A clearer view of every segment", text: "Work with source and target text, revision history, inline tags and document context in a segment-based editor.", to: "/features/cat-editor", link: "Explore the editor" },
  { id: "memory", number: "02", icon: BookOpen, label: "Translation memory", title: "Put previous work to work", text: "Use exact and fuzzy matches, concordance and leverage analysis to support reuse across projects.", to: "/features/translation-memory", link: "Explore translation memory" },
  { id: "terminology", number: "03", icon: Globe2, label: "Terminology", title: "Give important terms a home", text: "Organise multilingual concepts and review preferred, admitted and forbidden terms alongside the work.", to: "/features/terminology", link: "Explore terminology" },
  { id: "workflow", number: "04", icon: Workflow, label: "Project workflow", title: "Make every handoff visible", text: "Organise projects, assignments, workflow stages and approvals around the people responsible for them.", to: "/features/workflow", link: "Explore workflows" },
  { id: "quality", number: "05", icon: ListChecks, label: "Linguistic quality", title: "Combine checks with judgement", text: "Bring automated checks, human review and versioned MQM-style quality evaluation into the same process.", to: "/features/quality", link: "Explore quality" },
  { id: "delivery", number: "06", icon: FileCheck2, label: "Delivery & reporting", title: "Keep the evidence with the work", text: "Package deliverables, inspect verification evidence and use reporting to understand operational state.", to: "/features/delivery-reporting", link: "Explore delivery and reporting" },
  { id: "security", number: "07", icon: ShieldCheck, label: "Administration & security", title: "Access, scoped to the work", text: "Manage organisation access and roles with session security, TOTP MFA, OIDC sign-in and SCIM provisioning where configured.", to: "/security", link: "Explore security" },
  { id: "integrations", number: "08", icon: Network, label: "API & integrations", title: "Connect through documented interfaces", text: "Use scoped API credentials and signed webhook events. External systems and identity providers require configuration.", to: "/integrations", link: "Explore the API" },
];

const journey = [
  ["01", "Prepare", "Create a project and bring in source files."],
  ["02", "Translate", "Work segment by segment with language resources."],
  ["03", "Review", "Assess quality, resolve findings and record decisions."],
  ["04", "Deliver", "Assemble a package and inspect its evidence."],
];

const Arrow = () => <ArrowRight size={16} aria-hidden="true" />;

export const PlatformShowcase: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <>
    <div className="p32-hero">
      <div className="vc-container">
        <Breadcrumbs trail={[{ label: "Home", to: "/home" }, { label: "Platform" }]} onNavigate={onNavigate} />
        <div className="p32-hero__grid">
          <div className="p32-hero__copy">
            <span className="vc-eyebrow">The VeritasCAT platform</span>
            <h1>An integrated translation-production environment</h1>
            <p>From the first segment to the final handover, bring language work, review and operational records together in one connected workspace.</p>
            <div className="vc-btn-row"><a className="vc-btn vc-btn--accent" href="#capabilities">Explore capabilities <ArrowDownRight size={16} aria-hidden="true" /></a><a className="p32-hero__secondary" href="#how-it-works">See how it works <Arrow /></a></div>
            <div className="p32-hero__meta"><span>TRANSLATE</span><span>REVIEW</span><span>DELIVER</span></div>
          </div>
          <div className="p32-hero__visual"><div className="p32-visual-label"><span>THE WORKSPACE</span><span>PRODUCT ILLUSTRATION</span></div><CatEditorPreview /><p>Illustrative interface · synthetic project data</p></div>
        </div>
      </div>
    </div>

    <Section id="capabilities" className="p32-capabilities">
      <div className="p32-heading-row"><div><span className="vc-eyebrow">A connected platform</span><h2 className="p31-heading">Built around the work.<br /><em>Designed for the people.</em></h2></div><p>Explore the capabilities that support translators, reviewers, project managers, administrators and clients at each stage.</p></div>
      <div className="p32-card-grid">
        {capabilities.map(({ id, number, icon: Icon, label, title, text, to, link }) => <article className="p32-capability" id={id} key={id}>
          <div className="p32-card-top"><span>{number} / {label}</span><Icon size={22} aria-hidden="true" /></div>
          <h3>{title}</h3><p>{text}</p>
          <PublicLink className="p31-card-link" to={to} onNavigate={onNavigate}>{link} <Arrow /></PublicLink>
        </article>)}
      </div>
    </Section>

    <Section variant="subtle" id="how-it-works" className="p32-journey-section">
      <div className="p32-heading-row"><div><span className="vc-eyebrow">From source to handover</span><h2 className="p31-heading">A workflow you can<br /><em>follow through.</em></h2></div><p>A simplified view of the lifecycle. The stages and responsibilities used in a project depend on its configuration.</p></div>
      <ol className="p32-journey">{journey.map(([number, title, text]) => <li key={number}><span>{number}</span><h3>{title}</h3><p>{text}</p></li>)}</ol>
      <div className="p32-workflow-preview"><div><span className="p32-overline">A shared operational record</span><h3>Different roles.<br />Connected decisions.</h3><p>Translators work on assigned segments. Reviewers record findings. Project managers coordinate stages and delivery; clients have a scoped handover view.</p><PublicLink to="/features/workflow" onNavigate={onNavigate} className="p31-card-link">Explore project workflows <Arrow /></PublicLink></div><WorkflowPreview /></div>
    </Section>

    <Section className="p32-editor-section">
      <div className="p32-feature-split"><div className="p32-editor-preview"><CatEditorPreview note="Illustrative interface and synthetic data. Not a live product demo." /></div><div><span className="vc-eyebrow">Inside the workspace</span><h2 className="p31-heading">The details matter.<br /><em>Keep them in view.</em></h2><p>Source and target segments sit alongside translation memory, terminology and review context. Direction is handled separately for source and target, including right-to-left languages. Supported workflows include Office and XLIFF formats; PDF extraction and export have format-specific limits.</p><ul className="p32-check-list"><li><CheckCircle2 size={18} aria-hidden="true" />Segment status and revision-aware editing</li><li><CheckCircle2 size={18} aria-hidden="true" />Inline tags and document context</li><li><CheckCircle2 size={18} aria-hidden="true" />Memory matches and terminology recognition</li></ul><details className="p32-note"><summary>See a language-direction example</summary><div className="p32-language-example"><p><strong>Source · English</strong><br /><span lang="en" dir="ltr">Review the source document.</span></p><p><strong>Target · Persian</strong><br /><span lang="fa" dir="rtl">سند منبع را بررسی کنید.</span></p><small>Illustrative text only; not a live translation.</small></div></details><PublicLink to="/features/cat-editor" onNavigate={onNavigate} className="p31-card-link">Discover the editor <Arrow /></PublicLink></div></div>
    </Section>

    <Section variant="subtle" className="p32-quality-section">
      <div className="p32-feature-split p32-feature-split--reverse"><div><span className="vc-eyebrow">Quality and evidence</span><h2 className="p31-heading">Review with context.<br /><em>Deliver with a record.</em></h2><p>Automated checks help surface issues for human review. Versioned MQM-style profiles and recorded decisions support a more structured quality process; delivery evidence records what was checked.</p><PublicLink to="/features/quality" onNavigate={onNavigate} className="p31-card-link">Explore linguistic quality <Arrow /></PublicLink><PublicLink to="/features/delivery-reporting" onNavigate={onNavigate} className="p31-card-link p32-second-link">Explore delivery evidence <Arrow /></PublicLink></div><div className="p32-quality-preview"><QualityPreview /></div></div>
    </Section>

    <Section className="p32-architecture">
      <div className="p32-heading-row"><div><span className="vc-eyebrow">Architecture & access</span><h2 className="p31-heading">One platform.<br /><em>Distinct responsibilities.</em></h2></div><p>Access is scoped by organisation and role. API and identity capabilities depend on deployment configuration and permissions.</p></div>
      <div className="p32-architecture-grid"><div><Boxes aria-hidden="true" /><h3>Workspaces & roles</h3><p>Organisation-scoped projects and role-specific views for production and handover.</p></div><div><KeyRound aria-hidden="true" /><h3>Identity & controls</h3><p>Sessions, TOTP MFA, OIDC SSO and SCIM provisioning when configured.</p></div><div><Network aria-hidden="true" /><h3>APIs & events</h3><p>Scoped credentials and signed webhooks—not a catalogue of prebuilt connectors.</p></div></div>
      <details className="p32-note"><summary>What is not implied by this overview?</summary><p>Illustrations are not live environments. Configuration and availability vary by deployment. No certification, external connector, customer metric or service guarantee is claimed here.</p></details>
    </Section>

    <Section className="p32-close"><div className="p32-close__box"><div><span className="p32-overline">Explore the platform</span><h2 className="p31-heading">Start with the work<br /><em>that matters to you.</em></h2><p>Go deeper into the tools and controls behind VeritasCAT.</p></div><div className="p32-close__links"><PublicLink to="/features/cat-editor" onNavigate={onNavigate} className="vc-btn vc-btn--accent">Explore the workspace <Arrow /></PublicLink><PublicLink to="/security" onNavigate={onNavigate} className="p32-close__secondary">Read about security <Arrow /></PublicLink></div></div></Section>
  </>
);
