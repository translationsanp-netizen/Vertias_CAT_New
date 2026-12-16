import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES, LimitationBlock } from "../product/Evidence";
import { ProductPlate } from "../product/ProductPlate";

/**
 * `/roles/translators` and `/solutions/institutions`.
 *
 * Both are real audiences with different boundaries. The translator page never promises work,
 * payment or self-registration; access is granted by an organisation. The institutional page leads
 * with a package a recipient can verify, and states plainly that signing is conditional.
 */

const Arrow = ({ size = 15 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" className="vc-btn__arrow">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const AccessPanel: React.FC<{ title: string; rows: Array<[string, string]>; note: string }> = ({
  title,
  rows,
  note,
}) => (
  <aside className="p40-access-panel" aria-label={title}>
    <span className="p40-access-panel__label">{title}</span>
    <div className="p40-access-panel__rows">
      {rows.map(([key, value]) => (
        <div key={key}>
          <span>{key}</span>
          <strong>{value}</strong>
        </div>
      ))}
    </div>
    <p>{note}</p>
  </aside>
);

const Story: React.FC<{
  index: string;
  eyebrow: string;
  title: React.ReactNode;
  children: React.ReactNode;
  plate: React.ReactNode;
  reverse?: boolean;
}> = ({ index, eyebrow, title, children, plate, reverse }) => (
  <div className={`p40-story${reverse ? " p40-story--reverse" : ""}`}>
    <div className="p40-story__copy">
      <p className="p40-eyebrow"><span className="p40-eyebrow__index">{index}</span>{eyebrow}</p>
      <h2 className="p40-story__title">{title}</h2>
      {children}
    </div>
    <div className="p40-story__figure">{plate}</div>
  </div>
);

const Cta: React.FC<{
  to: string;
  label: string;
  onNavigate: (to: string) => void;
  secondary?: boolean;
  dark?: boolean;
}> = ({ to, label, onNavigate, secondary, dark }) => (
  <PublicLink
    to={to}
    onNavigate={onNavigate}
    className={`vc-btn ${
      dark ? "vc-btn--ghost-on-dark" : secondary ? "vc-btn--secondary" : "vc-btn--accent"
    }`}
  >
    {label} <Arrow />
  </PublicLink>
);

/* ── Individual translators ─────────────────────────────────────────────── */

export const TranslatorsPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p40-page p40-audience-page">
    <header className="p40-page-hero">
      <div className="vc-container">
        <nav className="p40-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink>
          <span aria-hidden="true">/</span>
          <PublicLink to="/solutions" onNavigate={onNavigate}>Solutions</PublicLink>
          <span aria-hidden="true">/</span>
          <span aria-current="page">Individual translators</span>
        </nav>
        <div className="p40-page-hero__grid">
          <div>
            <p className="p40-eyebrow"><span className="p40-eyebrow__dot" aria-hidden="true" />Solutions · Individual translators</p>
            <h1 className="p40-page-title">A queue of your own, <em>not the organisation&rsquo;s portfolio.</em></h1>
            <p className="p40-page-lede">
              Individual translators work inside VeritasCAT on access granted by an organisation.
              There is no public self-service sign-up. What an individual gets is a scoped
              workspace: the documents actually assigned to them, and nothing else.
            </p>
            <div className="p40-page-actions">
              <Cta to="/platform/translation-production" label="Explore the editor" onNavigate={onNavigate} />
              <Cta to="/platform/review" label="How review works" onNavigate={onNavigate} dark />
            </div>
          </div>
          <AccessPanel
            title="Access model"
            rows={[
              ["Access", "Granted by an organisation"],
              ["Scope", "Assigned documents only"],
              ["Account", "No public registration"],
            ]}
            note="No work volume, rate, availability or payment is promised by this page. Assignment depends on the organisation's projects."
          />
        </div>
      </div>
    </header>

    <section className="p40-section">
      <div className="vc-container">
        <Story
          index="01"
          eyebrow="The queue"
          title={<>Work is scoped by assignment, <em>not by tenant.</em></>}
          plate={
            <ProductPlate
              capture={CAPTURES.C06}
              crop="wide"
              chrome
              chromeLabel="app.veritascat.com · my work · demonstration workspace"
              note="Two documents, both assigned to the signed-in translator. The figures are that translator's remaining words, not the project's."
            />
          }
        >
          <p>
            My Work is a translator&rsquo;s own queue. It lists the documents assigned to that person,
            with words pending, review state and due date. It does not show the rest of the project,
            and it does not show another translator&rsquo;s work.
          </p>
          <p>
            Assignment is enforced in the application, not only reflected in the navigation. A
            translator cannot write to a document they are not assigned to.
          </p>
        </Story>
      </div>
    </section>

    <section className="p40-section p40-paper">
      <div className="vc-container">
        <Story
          index="02"
          eyebrow="The editor"
          title={<>The source, the target, <em>and the record around them.</em></>}
          reverse
          plate={
            <ProductPlate
              capture={CAPTURES.C05}
              crop="wide"
              chrome
              chromeLabel="app.veritascat.com · CAT translation editor · demonstration workspace"
              annotations={[{ label: "101% match", detail: "offered, not applied", place: "tr", tone: "cyan" }]}
              note="Source and target side by side, with a context match from the same document and a review badge on the second revision."
            />
          }
        >
          <p>
            The editor keeps the document structure around the sentence, so translation work is never
            detached from the heading, table cell or footnote it belongs to. Every edit creates a new
            revision; a reviewer&rsquo;s decision is attached to the revision it was made against.
          </p>
          <p>
            Translation-memory matches appear with their percentage and source memory. They are
            offered, not applied: nothing is written into a segment without the translator choosing
            to insert it. Concordance search finds how a phrase was rendered elsewhere in the
            project&rsquo;s history.
          </p>
        </Story>
      </div>
    </section>

    <section className="p40-section">
      <div className="vc-container">
        <div className="p40-section-head">
          <p className="p40-eyebrow"><span className="p40-eyebrow__index">03</span>The boundary</p>
          <h2 className="p40-section-title">Translation is not <em>the whole of delivery.</em></h2>
        </div>
        <div className="p40-boundary">
          <div><span>01</span><strong>Review belongs to the record</strong><p>A reviewer records the decision against the revision. It is not inferred from a comment.</p></div>
          <div><span>02</span><strong>Packaging belongs to the project</strong><p>Delivery is assembled and checked by the organisation accountable for the work.</p></div>
          <div><span>03</span><strong>Signing belongs to the authority</strong><p>A translator cannot sign a delivery. The signature is a statement by the party accepting responsibility.</p></div>
        </div>
        <div className="p40-story__actions">
          <Cta to="/platform/translation-production" label="Translation production" onNavigate={onNavigate} />
          <Cta to="/platform/translation-memory" label="Translation memory" onNavigate={onNavigate} secondary />
          <Cta to="/platform/review" label="Review and approval" onNavigate={onNavigate} secondary />
        </div>
      </div>
    </section>

    <section className="p40-section p40-paper">
      <div className="vc-container">
        <LimitationBlock
          title="What this page does not claim"
          items={[
            "There is no public registration, no self-service trial and no individual subscription. Individual access is granted by an organisation that uses the platform.",
            "No rates, minimum volumes or guaranteed work volume are stated. Assignment depends on the organisation's projects.",
            "The demonstration organisation is fictional. The screenshots show a seeded data set, not a client engagement.",
            "Mobile applications are not claimed. The workspace is a web application.",
          ]}
        />
      </div>
    </section>
  </div>
);

/* ── Institutions and public bodies ─────────────────────────────────────── */

export const InstitutionsPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p40-page p40-audience-page">
    <header className="p40-page-hero">
      <div className="vc-container">
        <nav className="p40-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink>
          <span aria-hidden="true">/</span>
          <PublicLink to="/solutions" onNavigate={onNavigate}>Solutions</PublicLink>
          <span aria-hidden="true">/</span>
          <span aria-current="page">Institutions</span>
        </nav>
        <div className="p40-page-hero__grid">
          <div>
            <p className="p40-eyebrow"><span className="p40-eyebrow__dot" aria-hidden="true" />Solutions · Institutions and public bodies</p>
            <h1 className="p40-page-title">A delivery you can check, <em>not one you have to trust.</em></h1>
            <p className="p40-page-lede">
              An institution that issues, files or relies on translated documents has a problem that
              ordinary translation tools do not answer: a year later, someone has to establish what
              was delivered, who approved it, and whether the copy in front of them is the copy that
              was signed.
            </p>
            <div className="p40-page-actions">
              <Cta to="/verify" label="Read the verification process" onNavigate={onNavigate} />
              <Cta to="/platform/delivery" label="Delivery integrity" onNavigate={onNavigate} dark />
            </div>
          </div>
          <AccessPanel
            title="What can be established"
            rows={[
              ["Package", "Per-file SHA-256 and archive hash"],
              ["Approval", "Named reviewer and revision"],
              ["Signature", "Conditional on configured authority"],
            ]}
            note="Verification proves the bytes and the record. It does not prove that a translation is accurate or legally certified."
          />
        </div>
      </div>
    </header>

    <section className="p40-section">
      <div className="vc-container">
        <Story
          index="01"
          eyebrow="Delivery evidence"
          title={<>The question is not whether it was sent. <em>It is what arrived.</em></>}
          plate={
            <ProductPlate
              capture={CAPTURES.C17}
              crop="wide"
              chrome
              chromeLabel="app.veritascat.com · client handover · delivery attestation"
              annotations={[{ label: "Signed & verified", detail: "Ed25519 · demo-key-1", place: "tr", tone: "green" }]}
              note="The delivery attestation names the algorithm, key identifier, schema version and manifest fingerprint. Signing is conditional."
            />
          }
        >
          <p>
            A signature is not a language-quality assessment; that judgement belongs to review and
            remains distinct. The integrity question is whether the files match the delivery record.
            Every package records per-file digests and an archive hash.
          </p>
          <p>
            Where a signing authority is configured, an attestation binds that information to an
            identified key; otherwise the delivery is explicitly unsigned and says so.
          </p>
        </Story>
      </div>
    </section>

    <section className="p40-section p40-paper">
      <div className="vc-container">
        <Story
          index="02"
          eyebrow="Approval"
          title={<>Approval is a record, <em>not a conversation.</em></>}
          reverse
          plate={
            <ProductPlate
              capture={CAPTURES.C09}
              crop="wide"
              chrome
              chromeLabel="app.veritascat.com · review queue · demonstration workspace"
              note="The decision row records a named reviewer, a revision and a written basis."
            />
          }
        >
          <p>
            Delivery cannot proceed on a document that has not been approved. The approval carries
            the reviewer&rsquo;s name, the time and their written basis, attached to the revision
            they actually read. A document edited after approval is not the document that was
            approved, and the lifecycle distinguishes the two states.
          </p>
          <p>
            That distinction matters to an institution because it turns &ldquo;we reviewed it&rdquo;
            into a record that can be produced later.
          </p>
        </Story>
      </div>
    </section>

    <section className="p40-section">
      <div className="vc-container">
        <div className="p40-section-head">
          <p className="p40-eyebrow"><span className="p40-eyebrow__index">03</span>Verification</p>
          <h2 className="p40-section-title">No account is needed <em>to check a package.</em></h2>
        </div>
        <div className="p40-verify-steps">
          <div><span>01</span><strong>Receive</strong><p>Package, manifest and attestation.</p></div>
          <div><span>02</span><strong>Fetch the key</strong><p>Public key for the named key identifier.</p></div>
          <div><span>03</span><strong>Verify</strong><p>Ed25519 signature over the canonical payload.</p></div>
          <div><span>04</span><strong>Compare</strong><p>Every listed file against its digest.</p></div>
        </div>
        <div className="p40-story__actions">
          <Cta to="/verify" label="How verification works" onNavigate={onNavigate} />
          <Cta to="/security" label="Security and boundaries" onNavigate={onNavigate} secondary />
        </div>
      </div>
    </section>

    <section className="p40-section p40-paper">
      <div className="vc-container">
        <LimitationBlock
          title="What this page does not claim"
          items={[
            "No certification, accreditation, government approval or audit attestation is claimed. The platform produces its own delivery attestation; it is not a third-party certification.",
            "Not every delivery is signed. A package is signed when the deployment has a signing key configured; otherwise it is delivered unsigned, and the interface says so.",
            "Signing proves integrity and origin of the package. It does not prove that the translation is correct, nor that the recipient is legally entitled to rely on it.",
            "Signature status, key identification and failure behaviour are documented on the verification page. Read that page before relying on a delivery for an accountable process.",
          ]}
        />
      </div>
    </section>
  </div>
);
