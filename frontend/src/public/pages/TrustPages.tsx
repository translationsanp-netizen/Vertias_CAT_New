import React from "react";
import { AlertTriangle, ArrowRight, CheckCircle2, Mail, ShieldCheck } from "lucide-react";
import { SIGN_IN_LABEL, SIGN_IN_PATH } from "../content";
import { Breadcrumbs, PublicLink, Section, SectionHead } from "../PublicShell";
import { IntegrationPreview } from "../ProductPreview";
import { P41Eyebrow } from "../phase41/UI";

type Nav = (to: string) => void;

const PageHead: React.FC<{
  eyebrow: string;
  title: string;
  lede: string;
  crumb: string;
  onNavigate: Nav;
  aside?: React.ReactNode;
}> = ({ eyebrow, title, lede, crumb, onNavigate, aside }) => (
  <div className="p41-page-hero vc-page-head">
    <div className="vc-container p41-inner">
      <Breadcrumbs trail={[{ label: "Home", to: "/" }, { label: crumb }]} onNavigate={onNavigate} />
      <div className={`p40-page-head__layout${aside ? " p40-page-head__layout--aside" : ""}`}>
        <div className="p40-page-head__copy">
          <P41Eyebrow dark>{eyebrow}</P41Eyebrow>
          <h1 className="p41-page-hero__title">{title}</h1>
          <p className="p41-page-hero__lede">{lede}</p>
        </div>
        {aside ? <div className="p40-page-head__aside">{aside}</div> : null}
      </div>
    </div>
  </div>
);

/* ── Integrations ──────────────────────────────────────────────────────────── */

export const IntegrationsPage: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <>
    <PageHead
      eyebrow="Integrations and API"
      title="A documented API, signed events, and identity that is already yours"
      lede="VeritasCAT exposes the integration surface it actually implements. Nothing below is a roadmap item or a partner logo — each capability described here is part of the shipped platform."
      crumb="Integrations"
      onNavigate={onNavigate}
      aside={
        <div className="p40-assurance-panel">
          <span className="p40-assurance-panel__label">Integration boundaries</span>
          <ul>
            <li><strong>API</strong><span>Scoped bearer credentials, idempotent writes.</span></li>
            <li><strong>Webhooks</strong><span>Signed, bounded retry, attempt history.</span></li>
            <li><strong>Identity</strong><span>OIDC and SCIM, configuration-gated.</span></li>
            <li><strong>Connectors</strong><span>No pre-built third-party connectors claimed.</span></li>
          </ul>
        </div>
      }
    />

    <Section>
      <div className="vc-notice">
        <div className="vc-notice__title">
          <ShieldCheck size={16} aria-hidden="true" /> A note on what is not here
        </div>
        <p>
          There are no pre-built connectors to third-party TMS, CMS or vendor platforms on this page, because none
          have been built and verified. If a system can make an authenticated HTTP request, it can use the API
          below; anything beyond that is a discussion, not a claim.
        </p>
      </div>
    </Section>

    <Section>
      <SectionHead
        eyebrow="API"
        title="Credential-authenticated access with a closed scope vocabulary"
        lede="API access is deliberate rather than ambient: a credential is issued with explicit scopes, stored as a keyed hash, revealed once, and revoked terminally."
      />
      <div className="vc-grid vc-grid--2" style={{ alignItems: "start" }}>
        <div className="vc-card">
          <span className="vc-card__title">Authentication and scopes</span>
          <ul className="vc-card__list">
            <li>Bearer credentials with a one-time secret reveal at issue time</li>
            <li>A closed scope vocabulary — reads and writes for projects, documents, translation memory, glossary, quality, reports and webhooks</li>
            <li>Write implies read; an unrecognised scope is refused rather than ignored</li>
            <li>Terminal revocation, with credential expiry configurable per organisation</li>
            <li>Every authentication failure returns the same response, so a stolen credential cannot be probed for validity</li>
          </ul>
        </div>
        <div className="vc-card">
          <span className="vc-card__title">Safe writes</span>
          <ul className="vc-card__list">
            <li>Idempotency keys that return the original outcome on replay instead of performing the write twice</li>
            <li>A conflicting body under the same key is refused rather than silently answered with the earlier result</li>
            <li>Per-credential and per-organisation rate limits, reported in response headers</li>
            <li>Structured error responses with a stable error code and a retryable flag</li>
          </ul>
        </div>
      </div>
    </Section>

    <Section variant="subtle">
      <div className="vc-feature-block">
        <div>
          <span className="vc-eyebrow">Webhooks</span>
          <h2 className="vc-heading-lg">Events that are signed and can be verified</h2>
          <p className="vc-lede" style={{ marginTop: 18 }}>
            Domain events are delivered to endpoint URLs you register. Each delivery is signed, retried with bounded
            backoff, and recorded with an append-only attempt history.
          </p>
          <p className="vc-body" style={{ marginTop: 14 }}>
            Events cover document creation, approval and export, project creation, glossary updates, quality
            evaluation completion, delivery publication and workflow transitions. Delivery is at-least-once with no
            ordering guarantee, so a receiver deduplicates on the event id — which is exactly what the headers are
            for.
          </p>
          <ul className="vc-bullets">
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>HMAC-SHA256 signature over the timestamp and body, so a captured request cannot be replayed.</span>
            </li>
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>Bounded exponential retry; a rejection is not retried forever and ends in a terminal dead-letter.</span>
            </li>
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>
                Endpoint URLs are validated against an outbound policy, and the delivered address is the address
                that was checked.
              </span>
            </li>
          </ul>
        </div>
        <div className="vc-feature-block__media">
          <IntegrationPreview />
        </div>
      </div>
    </Section>

    <Section>
      <SectionHead
        eyebrow="Identity"
        title="Federated sign-in and directory provisioning"
        lede="For organisations that do not want another set of credentials, identity can be attached to the provider the organisation already uses."
      />
      <div className="vc-grid vc-grid--3">
        <div className="vc-card">
          <span className="vc-card__title">OIDC single sign-on</span>
          <span className="vc-card__body">
            Per-organisation identity providers with an explicit handoff back into the application, so a user signs
            in once against the organisation's provider.
          </span>
        </div>
        <div className="vc-card">
          <span className="vc-card__title">SCIM provisioning</span>
          <span className="vc-card__body">
            Directory-driven membership with scoped SCIM tokens, so joining or leaving an organisation is managed
            where the directory already manages it.
          </span>
        </div>
        <div className="vc-card">
          <span className="vc-card__title">Multi-factor authentication</span>
          <span className="vc-card__body">
            TOTP enrolment with recovery codes, plus an organisation-level policy that can require MFA for
            privileged roles.
          </span>
        </div>
      </div>
    </Section>

    <Section variant="subtle">
      <div className="vc-related">
        <div className="vc-related__grid">
          <PublicLink to="/security" onNavigate={onNavigate} className="vc-related__link">
            Security overview <ArrowRight size={14} aria-hidden="true" />
          </PublicLink>
          <PublicLink to="/solutions/enterprise" onNavigate={onNavigate} className="vc-related__link">
            Enterprise localization <ArrowRight size={14} aria-hidden="true" />
          </PublicLink>
          <PublicLink to="/contact" onNavigate={onNavigate} className="vc-related__link">
            Ask a technical question <ArrowRight size={14} aria-hidden="true" />
          </PublicLink>
        </div>
      </div>
    </Section>
  </>
);

/* ── Security ──────────────────────────────────────────────────────────────── */

export const SecurityPage: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <>
    <PageHead
      eyebrow="Security"
      title="What the platform does, and what we are not claiming"
      lede="Security pages are usually a list of logos and a certification badge. This one describes the controls that exist in the software, and is explicit about the assurance we cannot yet offer."
      crumb="Security"
      onNavigate={onNavigate}
      aside={
        <div className="p40-assurance-panel">
          <span className="p40-assurance-panel__label">Assurance status</span>
          <ul>
            <li><strong>Enforced controls</strong><span>The controls listed below are implemented and tested.</span></li>
            <li><strong>Certification</strong><span>No SOC 2, ISO 27001 or third-party attestation is claimed.</span></li>
            <li><strong>Availability</strong><span>No uptime commitment is published.</span></li>
            <li><strong>Absence statement</strong><span>Stated here rather than hidden behind a badge.</span></li>
          </ul>
        </div>
      }
    />

    <Section>
      <div className="vc-notice vc-notice--pending">
        <div className="vc-notice__title">
          <AlertTriangle size={16} aria-hidden="true" /> No certification claim is made
        </div>
        <p>
          VeritasCAT does not currently hold a published SOC 2, ISO 27001 or similar attestation, and this website
          will not display one until an audit has been completed and the report approved for distribution. There is
          also no uptime commitment stated here. If a procurement process requires either, tell us — saying so
          plainly is more useful than a badge that means nothing.
        </p>
      </div>
    </Section>

    <Section>
      <SectionHead
        eyebrow="Access control"
        title="Separation that is enforced below the interface"
        lede="Hiding a link is not access control. The boundaries below are enforced in the application and, where it matters, in the database."
      />
      <div className="p40-security-ledger">
        <div><span>01</span><h3>Tenant isolation</h3><p>Records belong to an organisation, and queries are scoped to the caller's organisation. A request for another tenant's record is refused as not found rather than served and filtered.</p></div>
        <div><span>02</span><h3>Role-based authorization</h3><p>Distinct roles for platform administration, organisation administration, project management, translation, review and client handover. Sensitive administrative surfaces are restricted to organisation administrators.</p></div>
        <div><span>03</span><h3>Authentication</h3><p>Session-based authentication with password policy enforcement and login abuse protection, TOTP multi-factor authentication with recovery codes, and OIDC federation for organisations that require it.</p></div>
        <div><span>04</span><h3>Secret handling</h3><p>API credentials are stored as keyed hashes and shown once at issue time. Webhook signing secrets are encrypted at rest and never returned again after issuance. Neither is written to logs or audit records.</p></div>
      </div>
    </Section>

    <Section variant="subtle">
      <SectionHead
        eyebrow="Data and delivery"
        title="Integrity you can check"
        lede="Content integrity and delivery integrity are separate problems, and both are addressed explicitly."
      />
      <div className="p40-security-ledger p40-security-ledger--three">
        <div><span>01</span><h3>Audit records</h3><p>Administrative and security-relevant actions are recorded with the actor and the outcome, so a change can be attributed rather than inferred.</p></div>
        <div><span>02</span><h3>Delivery evidence</h3><p>Delivery packages record their contents, verify the assembled result, and can be signed so a deliverable can be tied to the content it was built from.</p></div>
        <div><span>03</span><h3>Outbound policy</h3><p>Webhook endpoints are restricted to HTTPS on approved ports, and the outbound request is pinned to the address that was validated — so a hostname that resolves privately later cannot be reached.</p></div>
      </div>
    </Section>

    <Section>
      <div className="vc-prose">
        <h2>Reporting a security issue</h2>
        <p>
          If you believe you have found a vulnerability in VeritasCAT, please report it privately rather than
          publicly. Use the contact route on this website and mark the message as a security report; include enough
          detail to reproduce the issue and a way to reach you.
        </p>
        <p>
          Please do not test against production tenants, do not access data that is not yours, and do not run
          automated scans that degrade service. We will acknowledge a report and tell you what we intend to do about
          it.
        </p>
        <p style={{ fontSize: 14, color: "var(--vc-text-muted)" }}>
          A formal disclosure policy and a dedicated security mailbox are pending owner approval and are listed on
          the launch checklist. Until then, the contact route below is the correct channel.
        </p>
      </div>
    </Section>
  </>
);

/* ── About ─────────────────────────────────────────────────────────────────── */

export const AboutPage: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <>
    <PageHead
      eyebrow="About"
      title="Translation technology for organisations that have to prove what they did"
      lede="VeritasCAT is a translation management and computer-assisted translation platform built for professional language operations — the kind where a deliverable has to be traceable to the workflow, terminology and quality decisions that produced it."
      crumb="About"
      onNavigate={onNavigate}
      aside={
        <div className="p40-assurance-panel">
          <span className="p40-assurance-panel__label">Institutional chain</span>
          <ol className="p40-institution-chain">
            <li><span>01</span><strong>Afghan Notary Public</strong><p>The institutional foundation.</p></li>
            <li><span>02</span><strong>Translation Management Unit</strong><p>The operating unit for language work and product development.</p></li>
            <li><span>03</span><strong>VeritasCAT</strong><p>The software developed by TMU and offered to other organisations.</p></li>
          </ol>
        </div>
      }
    />

    <Section>
      <div className="vc-feature-block">
        <div className="vc-prose">
          <h2 style={{ marginTop: 0 }}>Why it exists</h2>
          <p>
            Most translation work is not blocked by translating. It is blocked by coordination: finding the current
            version, agreeing on a term, proving a review happened, and answering a question about a delivery three
            months later. Those problems are structural, and a tool that only edits segments does not solve them.
          </p>
          <p>
            VeritasCAT was built the other way round. Workflow, quality and delivery are part of the data model, not
            features bolted onto an editor. That is why a stage transition, a review decision and a delivered package
            are all recorded facts about the same object.
          </p>
          <h2>How it is built</h2>
          <p>
            The platform is a single application with a relational database, with document interchange implemented as
            first-class format filters rather than conversions to an internal approximation. Where a claim about
            behaviour matters, it is covered by tests that assert the behaviour — including against a real PostgreSQL
            server for the guarantees that depend on database constraints.
          </p>
          <p>
            The platform is deliberately conservative about what it asserts. Where a capability is partial, it is
            described as partial. Where a certification does not exist, this website says so.
          </p>
        </div>
        <div className="vc-feature-block__media">
          <div className="vc-card" style={{ boxShadow: "none" }}>
            <span className="vc-card__title">At a glance</span>
            <ul className="vc-card__list">
              <li>Translation management and CAT in one application</li>
              <li>24 document and resource formats</li>
              <li>MQM-style linguistic quality with adjudication</li>
              <li>Workflow, delivery governance and signed evidence</li>
              <li>Federated identity, scoped API and signed webhooks</li>
            </ul>
          </div>
        </div>
      </div>
    </Section>

    <Section variant="subtle">
      <div className="vc-notice">
        <div className="vc-notice__title">
          <AlertTriangle size={16} aria-hidden="true" /> Organisation details pending
        </div>
        <p>
          Company registration details, leadership, locations and customer references are not published on this
          website yet. They will be added when the organisation provides approved, factual content — not written
          here as a placeholder that reads like fact.
        </p>
      </div>
    </Section>
  </>
);

/* ── Contact ───────────────────────────────────────────────────────────────── */

export const ContactPage: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <>
    <PageHead
      eyebrow="Contact"
      title="Talk to us about an evaluation"
      lede="Tell us how your translation operation runs today — the formats, the languages, the roles and the systems around it — and we will tell you honestly whether this platform fits."
      crumb="Contact"
      onNavigate={onNavigate}
      aside={
        <div className="p40-assurance-panel">
          <span className="p40-assurance-panel__label">Before you write</span>
          <ul>
            <li><strong>No form</strong><span>There is no connected submission endpoint on this site.</span></li>
            <li><strong>No sensitive data</strong><span>Do not send confidential source content in a first message.</span></li>
            <li><strong>Approved channel</strong><span>A public contact mailbox is pending owner approval.</span></li>
            <li><strong>Platform boundary</strong><span>Sign-in and account access remain in the application.</span></li>
          </ul>
        </div>
      }
    />

    <Section>
      <div className="vc-grid vc-grid--2" style={{ alignItems: "start" }}>
        <div>
          <h2 className="vc-heading-md" style={{ marginBottom: 14 }}>
            What to include
          </h2>
          <ul className="vc-bullets">
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>The formats you receive and the languages you deliver.</span>
            </li>
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>How many people touch a project, and in which roles.</span>
            </li>
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>The systems the platform would need to work alongside.</span>
            </li>
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>Any procurement or security requirement you already know about.</span>
            </li>
          </ul>
          <p className="vc-body" style={{ marginTop: 20, fontSize: 14 }}>
            Please do not send confidential source content or personal data in a first message. We will agree a
            channel for anything sensitive.
          </p>
        </div>

        <div>
          <div className="vc-notice vc-notice--pending">
            <div className="vc-notice__title">
              <AlertTriangle size={16} aria-hidden="true" /> The enquiry form is not live yet
            </div>
            <p>
              There is no approved submission endpoint for this website, so no form is shown — a form that silently
              discards a message is worse than no form at all. The address below is the channel to use until the
              form is connected and its privacy basis is approved.
            </p>
          </div>
          <div className="vc-card" style={{ marginTop: 18 }}>
            <span className="vc-card__title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Mail size={17} aria-hidden="true" /> Contact address
            </span>
            <p className="vc-body" style={{ marginTop: 10, fontSize: 14.5 }}>
              The public contact mailbox is pending owner approval and will be published here before launch. It is
              recorded as an outstanding item on the launch checklist rather than invented.
            </p>
            <p className="vc-body" style={{ marginTop: 14, fontSize: 13.5, color: "var(--vc-text-muted)" }}>
              If you already have a working relationship with the team, use that channel and reference this site.
            </p>
          </div>
          <div style={{ marginTop: 18, display: "flex", flexWrap: "wrap", gap: 12 }}>
            <PublicLink to="/commercial" onNavigate={onNavigate} className="vc-btn vc-btn--secondary">
              Compare the offerings
            </PublicLink>
            <PublicLink to="/services/inquiry" onNavigate={onNavigate} className="vc-btn vc-btn--secondary">
              Prepare a service inquiry
            </PublicLink>
            <PublicLink to={SIGN_IN_PATH} onNavigate={onNavigate} className="vc-btn vc-btn--secondary">
              {SIGN_IN_LABEL} to the platform
            </PublicLink>
          </div>
        </div>
      </div>
    </Section>
  </>
);

/* ── Legal ─────────────────────────────────────────────────────────────────── */

export const LegalPage: React.FC<{ kind: "privacy" | "terms"; onNavigate: Nav }> = ({
  kind,
  onNavigate,
}) => {
  const isPrivacy = kind === "privacy";
  return (
    <>
      <PageHead
        eyebrow="Legal"
        title={isPrivacy ? "Privacy notice" : "Terms of use"}
        lede={
          isPrivacy
            ? "This page will carry the privacy notice for the VeritasCAT public website. It is not yet approved for publication."
            : "This page will carry the terms of use for the VeritasCAT public website. They are not yet approved for publication."
        }
        crumb={isPrivacy ? "Privacy notice" : "Terms of use"}
        onNavigate={onNavigate}
      />
      <Section>
        <div className="vc-notice vc-notice--pending">
          <div className="vc-notice__title">
            <AlertTriangle size={16} aria-hidden="true" /> Not yet published
          </div>
          <p>
            {isPrivacy
              ? "No approved privacy notice exists for this website. Publishing drafted legal text as though it were reviewed and in force would be misleading, so this page states the position instead."
              : "No approved terms of use exist for this website. Presenting drafted terms as binding would be misleading, so this page states the position instead."}
          </p>
        </div>

        <div className="vc-prose" style={{ marginTop: 30 }}>
          <h2>{isPrivacy ? "What this means while the notice is pending" : "What this means while the terms are pending"}</h2>
          {isPrivacy ? (
            <>
              <p>
                This public website is a pre-launch product information site. It sets no cookies of its own, runs no
                analytics and loads no third-party tracking or advertising scripts. It does not host a contact form,
                so it does not collect submissions through the site.
              </p>
              <p>
                If you sign in to the VeritasCAT application, the application's own privacy arrangements apply to
                your account — they are a separate matter from this marketing site.
              </p>
              <p>
                Before this site is made public, the organisation must publish a reviewed privacy notice covering
                hosting, server logs and any contact channel that is later connected.
              </p>
            </>
          ) : (
            <>
              <p>
                This public website is provided for information about the VeritasCAT platform. Product descriptions
                on this site describe capabilities of the software; they are not an offer, a warranty, or a
                commitment to provide a service on particular terms.
              </p>
              <p>
                Use of the VeritasCAT application is governed by the agreement under which your organisation is
                granted access, not by these pages.
              </p>
              <p>
                Before this site is made public, the organisation must publish reviewed terms of use.
              </p>
            </>
          )}
          <h2>Outstanding before launch</h2>
          <p>
            Both legal documents are recorded as open items on the Phase 26 launch checklist. This page exists so
            that the routes resolve correctly and the gap is visible rather than hidden behind a placeholder that
            looks like a policy.
          </p>
        </div>
      </Section>
    </>
  );
};

/* ── 404 ───────────────────────────────────────────────────────────────────── */

export const NotFoundPage: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <Section>
    <div className="vc-notfound">
      <div className="vc-notfound__code">404</div>
      <h1 className="vc-heading-lg" style={{ marginTop: 12 }}>
        That page does not exist
      </h1>
      <p className="vc-lede" style={{ margin: "16px auto 0", textAlign: "left", maxWidth: 560 }}>
        The address may be mistyped, or the page may have moved. The rest of the site is still where you left it.
      </p>
      <div className="vc-btn-row" style={{ justifyContent: "center", marginTop: 28 }}>
        <PublicLink to="/" onNavigate={onNavigate} className="vc-btn vc-btn--primary">
          Back to the homepage
        </PublicLink>
        <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--secondary">
          Explore the platform
        </PublicLink>
      </div>
    </div>
  </Section>
);
