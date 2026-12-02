import React from "react";
import {
  ArrowRight,
  BadgeCheck,
  Boxes,
  CheckCircle2,
  FileCheck2,
  GitBranch,
  KeyRound,
  Layers,
  ShieldCheck,
  Sparkles,
  Webhook,
} from "lucide-react";
import { PLATFORM_CAPABILITIES, SIGN_IN_LABEL, SIGN_IN_PATH } from "../content";
import { CatEditorPreview, WorkflowPreview } from "../ProductPreview";
import { PublicLink, Section, SectionHead } from "../PublicShell";

const CAPABILITY_ICONS: Record<string, React.ReactNode> = {
  production: <Boxes size={20} aria-hidden="true" />,
  cat: <Layers size={20} aria-hidden="true" />,
  tm: <Sparkles size={20} aria-hidden="true" />,
  quality: <BadgeCheck size={20} aria-hidden="true" />,
  workflow: <GitBranch size={20} aria-hidden="true" />,
  reporting: <FileCheck2 size={20} aria-hidden="true" />,
  identity: <KeyRound size={20} aria-hidden="true" />,
  api: <Webhook size={20} aria-hidden="true" />,
};

export const HomePage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => {
  return (
    <>
      {/* ── Hero ─────────────────────────────────────────────────────────────── */}
      <section className="vc-hero">
        <div className="vc-hero__geometry" aria-hidden="true">
          <svg width="100%" height="100%" viewBox="0 0 1440 700" preserveAspectRatio="xMaxYMid slice">
            <polygon points="1440,0 1440,420 1080,0" fill="#153147" />
            <polygon points="1440,120 1440,300 1250,0 1360,0" fill="#0678aA" opacity="0.35" />
            <rect x="0" y="698" width="1440" height="2" fill="#06BEEF" />
          </svg>
        </div>
        <div className="vc-container vc-hero__inner">
          <div>
            <span className="vc-eyebrow">Enterprise translation technology</span>
            <h1 className="vc-heading-xl">
              Translation production that an enterprise can actually govern.
            </h1>
            <p className="vc-hero__lede">
              VeritasCAT is a translation management and computer-assisted translation platform: one controlled
              environment for linguists, reviewers, project managers and the systems around them — with quality,
              workflow and delivery recorded as evidence rather than reconstructed afterwards.
            </p>
            <div className="vc-btn-row vc-hero__actions">
              <PublicLink to="/contact" onNavigate={onNavigate} className="vc-btn vc-btn--accent">
                Talk to us about an evaluation
              </PublicLink>
              <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--on-dark">
                Explore the platform <ArrowRight size={15} aria-hidden="true" />
              </PublicLink>
            </div>
            <div className="vc-hero__meta">
              <span className="vc-hero__meta-item">
                <CheckCircle2 size={14} aria-hidden="true" /> Role-scoped access
              </span>
              <span className="vc-hero__meta-item">
                <CheckCircle2 size={14} aria-hidden="true" /> OIDC single sign-on and SCIM
              </span>
              <span className="vc-hero__meta-item">
                <CheckCircle2 size={14} aria-hidden="true" /> Signed webhook delivery
              </span>
              <span className="vc-hero__meta-item">
                <PublicLink to={SIGN_IN_PATH} onNavigate={onNavigate} className="vc-link-arrow" testId="hero-sign-in">
                  {SIGN_IN_LABEL} to the platform <ArrowRight size={13} aria-hidden="true" />
                </PublicLink>
              </span>
            </div>
          </div>
          <div>
            <CatEditorPreview />
          </div>
        </div>
      </section>

      {/* ── What it is ───────────────────────────────────────────────────────── */}
      <Section variant="default">
        <div className="vc-feature-block">
          <div>
            <span className="vc-eyebrow">The problem it addresses</span>
            <h2 className="vc-heading-lg">
              Translation work is usually held together by coordination, not by a system.
            </h2>
            <p className="vc-lede" style={{ marginTop: 18 }}>
              When the record of a job lives in inboxes, the state of the work is someone&rsquo;s recollection.
              Terminology drifts between linguists, quality assurance becomes a memory of what was agreed, and a
              client asking how a deliverable was produced gets an answer assembled by hand.
            </p>
            <p className="vc-body" style={{ marginTop: 16 }}>
              VeritasCAT puts the work, the state of the work and the evidence about the work in one place. That is
              a less exciting promise than &ldquo;faster translation&rdquo;, and it is the one that changes how a
              language operation is run.
            </p>
            <ul className="vc-bullets">
              <li>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>
                  Operational state is a record, not a recollection: every stage transition, review decision and
                  delivery is written down.
                </span>
              </li>
              <li>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>
                  Terminology and translation memory are shared resources, so quality compounds across projects
                  instead of resetting on each one.
                </span>
              </li>
              <li>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>
                  Access is scoped by organisation and role in the application and in the database, so a client or a
                  contractor sees only what they should.
                </span>
              </li>
            </ul>
          </div>
          <div className="vc-feature-block__media">
            <WorkflowPreview />
          </div>
        </div>
      </Section>

      {/* ── Capabilities ─────────────────────────────────────────────────────── */}
      <Section variant="subtle" id="capabilities">
        <SectionHead
          eyebrow="Platform capabilities"
          title="One environment, covering the whole production path"
          lede="From ingestion to delivery evidence, the capabilities below are parts of a single system rather than a set of products to be integrated on your side."
        />
        <div className="vc-grid vc-grid--4">
          {PLATFORM_CAPABILITIES.map((capability) => (
            <PublicLink
              key={capability.id}
              to={capability.to}
              onNavigate={onNavigate}
              className="vc-card vc-card--link"
              testId={`capability-${capability.id}`}
            >
              <span className="vc-card__icon">{CAPABILITY_ICONS[capability.id]}</span>
              <span className="vc-card__title">{capability.title}</span>
              <span className="vc-card__body">{capability.summary}</span>
              <span className="vc-card__footer">
                <span className="vc-link-arrow">
                  Learn more <ArrowRight size={13} aria-hidden="true" />
                </span>
              </span>
            </PublicLink>
          ))}
        </div>
      </Section>

      {/* ── Solution pathways ────────────────────────────────────────────────── */}
      <Section variant="default">
        <SectionHead
          eyebrow="Where it fits"
          title="Built for the two ways translation is actually run"
          lede="A language service provider and an in-house localization team have different pressures. The platform is the same; the emphasis is not."
        />
        <div className="vc-pathway">
          <div className="vc-pathway__card">
            <span className="vc-eyebrow">Language service providers</span>
            <h3 className="vc-heading-md" style={{ marginBottom: 12 }}>
              More throughput without more coordination
            </h3>
            <p className="vc-body" style={{ flexGrow: 1 }}>
              Project operations, linguist collaboration, terminology control, quality evidence and verifiable
              delivery — in one system that a growing team can run without adding project coordinators for every
              new account.
            </p>
            <div style={{ marginTop: 24 }}>
              <PublicLink to="/solutions/lsp" onNavigate={onNavigate} className="vc-link-arrow">
                For language service providers <ArrowRight size={13} aria-hidden="true" />
              </PublicLink>
            </div>
          </div>
          <div className="vc-pathway__card vc-pathway__card--dark">
            <span className="vc-eyebrow">Enterprise localization</span>
            <h3 className="vc-heading-md" style={{ marginBottom: 12 }}>
              Centralized production with governed access
            </h3>
            <p className="vc-body" style={{ flexGrow: 1, color: "inherit" }}>
              Federated identity, directory-driven provisioning, role and tenant separation below the interface,
              reproducible reporting and a scoped API for the systems that already surround your content.
            </p>
            <div style={{ marginTop: 24 }}>
              <PublicLink to="/solutions/enterprise" onNavigate={onNavigate} className="vc-link-arrow">
                For enterprise localization <ArrowRight size={13} aria-hidden="true" />
              </PublicLink>
            </div>
          </div>
        </div>
      </Section>

      {/* ── Quality and workflow ─────────────────────────────────────────────── */}
      <Section variant="subtle">
        <div className="vc-feature-block vc-feature-block--reverse">
          <div className="vc-feature-block__media">
            <CatEditorPreview note="Synthetic segment data for illustration." />
          </div>
          <div>
            <span className="vc-eyebrow">Linguistic quality</span>
            <h2 className="vc-heading-lg">Quality that can be shown to a client</h2>
            <p className="vc-lede" style={{ marginTop: 18 }}>
              Scoring runs against a versioned framework, not an improvised rubric. Evaluations are persisted with
              the profile that produced them, review decisions are recorded, and disagreement between reviewers is
              adjudicated with an explicit merged outcome.
            </p>
            <ul className="vc-bullets">
              <li>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>MQM-style category and severity frameworks with versioned scoring profiles.</span>
              </li>
              <li>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>Document-level evaluations and segment QA checks surfaced as a reviewable summary.</span>
              </li>
              <li>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>Adjudication that keeps both sides and records the merged result.</span>
              </li>
            </ul>
            <div style={{ marginTop: 26 }}>
              <PublicLink to="/features/quality" onNavigate={onNavigate} className="vc-link-arrow">
                Linguistic quality management <ArrowRight size={13} aria-hidden="true" />
              </PublicLink>
            </div>
          </div>
        </div>
      </Section>

      {/* ── Reporting, delivery, integration ─────────────────────────────────── */}
      <Section variant="default">
        <SectionHead
          eyebrow="Oversight and delivery"
          title="Reporting that means the same thing twice"
          lede="A number that changes when the page is refreshed cannot be quoted in a review. Reports resolve their period and store a snapshot, and deliveries carry verifiable evidence."
        />
        <div className="vc-grid vc-grid--3">
          <div className="vc-card">
            <span className="vc-card__icon">
              <FileCheck2 size={20} aria-hidden="true" />
            </span>
            <span className="vc-card__title">Reproducible reporting</span>
            <span className="vc-card__body">
              Report definitions resolve a date window and produce a stored snapshot, so a report read today can be
              re-read next quarter and still describe the same period.
            </span>
            <ul className="vc-card__list">
              <li>Scheduled subscriptions with an execution ledger</li>
              <li>Succeeded, failed and missed windows recorded separately</li>
              <li>Quality analytics across evaluations and reviews</li>
            </ul>
          </div>
          <div className="vc-card">
            <span className="vc-card__icon">
              <ShieldCheck size={20} aria-hidden="true" />
            </span>
            <span className="vc-card__title">Delivery governance</span>
            <span className="vc-card__body">
              Delivery assembles a package, records what it contains and verifies the result. Package evidence can be
              signed and independently verified against the content it was built from.
            </span>
            <ul className="vc-card__list">
              <li>Recorded package contents</li>
              <li>Signed evidence with a public verification key</li>
              <li>Export validation before release</li>
            </ul>
          </div>
          <div className="vc-card">
            <span className="vc-card__icon">
              <Webhook size={20} aria-hidden="true" />
            </span>
            <span className="vc-card__title">Integration without bespoke work</span>
            <span className="vc-card__body">
              A credential-authenticated API with a closed scope vocabulary, idempotent writes and signed webhook
              events that react to what happened in the platform.
            </span>
            <ul className="vc-card__list">
              <li>Scoped bearer credentials, hash-only storage</li>
              <li>Idempotency keys with replay protection</li>
              <li>Signed events with bounded retry and dead-lettering</li>
            </ul>
            <span className="vc-card__footer">
              <PublicLink to="/integrations" onNavigate={onNavigate} className="vc-link-arrow">
                Integrations and API <ArrowRight size={13} aria-hidden="true" />
              </PublicLink>
            </span>
          </div>
        </div>
      </Section>

      {/* ── Security ─────────────────────────────────────────────────────────── */}
      <Section variant="navy">
        <div className="vc-feature-block">
          <div>
            <span className="vc-eyebrow">Security</span>
            <h2 className="vc-heading-lg">Security described honestly</h2>
            <p className="vc-lede" style={{ marginTop: 18 }}>
              VeritasCAT is a platform handling commercially sensitive content, so access control is structural
              rather than cosmetic. What follows is what the software does — not a compliance claim. There is no
              certification to point at yet, and we are not going to imply one.
            </p>
            <ul className="vc-bullets">
              <li>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>Organisation and role separation enforced in the database, not only in the interface.</span>
              </li>
              <li>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>
                  TOTP multi-factor authentication with recovery codes and organisation-level MFA policy, plus
                  federated OIDC sign-in.
                </span>
              </li>
              <li>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>
                  API credentials stored as keyed hashes with a one-time reveal; webhook signing secrets encrypted at
                  rest, never returned after issuance.
                </span>
              </li>
              <li>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>Audit records for administrative and security-relevant actions.</span>
              </li>
            </ul>
            <div style={{ marginTop: 26 }}>
              <PublicLink to="/security" onNavigate={onNavigate} className="vc-link-arrow">
                How security is approached <ArrowRight size={13} aria-hidden="true" />
              </PublicLink>
            </div>
          </div>
          <div className="vc-feature-block__media" style={{ background: "rgba(255,255,255,0.04)", borderColor: "rgba(255,255,255,0.14)" }}>
            <div className="vc-preview" style={{ boxShadow: "none" }}>
              <div className="vc-preview__chrome">
                <div className="vc-preview__dots" aria-hidden="true">
                  <span className="vc-preview__dot" />
                  <span className="vc-preview__dot" />
                  <span className="vc-preview__dot" />
                </div>
                <span className="vc-preview__label">access policy · illustration</span>
              </div>
              <div className="vc-preview__body">
                <div className="vc-side-panel" style={{ background: "#f8fafc" }}>
                  <div className="vc-side-panel__title">Role</div>
                  <div className="vc-side-panel__row">
                    <span>Project manager</span>
                    <strong>Projects, assignments</strong>
                  </div>
                  <div className="vc-side-panel__row">
                    <span>Translator</span>
                    <strong>Assigned work</strong>
                  </div>
                  <div className="vc-side-panel__row">
                    <span>Reviewer</span>
                    <strong>Review queue</strong>
                  </div>
                  <div className="vc-side-panel__row">
                    <span>Client</span>
                    <strong>Handover only</strong>
                  </div>
                </div>
                <div className="vc-side-panel" style={{ background: "#f8fafc", marginTop: 10 }}>
                  <div className="vc-side-panel__title">Tenant scope</div>
                  <div className="vc-side-panel__row">
                    <span>Records visible</span>
                    <strong>Own organisation</strong>
                  </div>
                  <div className="vc-side-panel__row">
                    <span>Enforced</span>
                    <strong>Application + database</strong>
                  </div>
                </div>
              </div>
              <SyntheticLabel />
            </div>
          </div>
        </div>
      </Section>

      {/* ── CTA ──────────────────────────────────────────────────────────────── */}
      <Section>
        <div className="vc-cta">
          <div>
            <h2 className="vc-heading-lg">Evaluating translation technology?</h2>
            <p className="vc-body" style={{ color: "inherit" }}>
              Tell us how your operation runs today and we will tell you honestly whether this platform fits it —
              including where it does not.
            </p>
          </div>
          <div className="vc-btn-row">
            <PublicLink to="/contact" onNavigate={onNavigate} className="vc-btn vc-btn--accent">
              Contact us
            </PublicLink>
            <PublicLink to={SIGN_IN_PATH} onNavigate={onNavigate} className="vc-btn vc-btn--on-dark">
              {SIGN_IN_LABEL}
            </PublicLink>
          </div>
        </div>
      </Section>
    </>
  );
};

const SyntheticLabel: React.FC = () => (
  <div className="vc-synthetic-note">Illustrative policy summary. Not a customer configuration.</div>
);
