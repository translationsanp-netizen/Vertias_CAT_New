import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES, CaptureBlock, LimitationBlock } from "../product/Evidence";

/**
 * `/roles/translators` and `/solutions/institutions`.
 *
 * Both paths are linked from the primary navigation, so both have to exist and both have to be
 * substantively true. They are written to the same rule as the capability pages: every claim is
 * tied to a capture of the running application, a register row, or is explicitly marked as an
 * intention rather than a feature.
 *
 * ── What each page is allowed to say ─────────────────────────────────────────
 *
 * `/roles/translators` is the one audience page that describes an individual rather than an
 * organisation, and it is also the page where over-claiming is most tempting and least defensible.
 * Individual translators reach the platform through access granted by an organisation — there is no
 * public self-service sign-up. The page therefore describes the working experience (C06: a queue
 * scoped to assignment) and states the boundary (no public registration) rather than implying a
 * product you can buy as one person.
 *
 * `/solutions/institutions` is the audience the delivery model was actually built for: documents
 * that have to be provable. It leads with C17 and the verification route, because that is the part
 * of the platform an accountable institution can check rather than take on trust.
 */

const Arrow = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" aria-hidden="true" className="vc-btn__arrow">
    <path
      d="M2.5 8h11M9 3.5 13.5 8 9 12.5"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

const Related: React.FC<{ links: { to: string; label: string }[]; onNavigate: (to: string) => void }> = ({
  links,
  onNavigate,
}) => (
  <div className="vc-related">
    {links.map((link) => (
      <PublicLink key={link.to} to={link.to} onNavigate={onNavigate} className="vc-related__link">
        {link.label} <Arrow />
      </PublicLink>
    ))}
  </div>
);

/* ── Individual translators ─────────────────────────────────────────────────── */

export const TranslatorsPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="vc-product-page">
    <div className="vc-container">
      <div className="vc-product-head">
        <p className="vc-product-eyebrow">Who it is for · Individual translators</p>
        <h1 className="vc-product-h1">A queue of your own, not the organisation&rsquo;s portfolio.</h1>
        <p className="vc-product-lede">
          Individual translators work inside VeritasCAT on access granted by an organisation. There
          is no public self-service sign-up. What an individual gets is a scoped workspace: the
          documents actually assigned to them, and nothing else.
        </p>
      </div>

      <section className="vc-product-section">
        <h2 className="vc-product-h2">What the workspace looks like</h2>
        <p className="vc-product-body">
          My Work is a translator&rsquo;s own queue. It lists the documents that have been assigned
          to that person, with the words pending, the review state and the due date. It does not
          show the rest of the project, and it does not show another translator&rsquo;s work.
        </p>
        <CaptureBlock
          capture={CAPTURES.C06}
          note="Two documents, both assigned to the translator who is signed in. The figures beside each row are that translator's remaining words, not the project's."
        />
      </section>

      <section className="vc-product-section">
        <h2 className="vc-product-h2">Working on a segment</h2>
        <p className="vc-product-body">
          The editor pairs the source segment with its target and keeps the document structure around
          it, so a translated sentence is never detached from the heading, table cell or footnote it
          belongs to. Every edit creates a new revision. A reviewer&rsquo;s decision is attached to
          the revision it was made against.
        </p>
        <p className="vc-product-body">
          Translation memory matches appear with their percentage and their source memory. They are
          offered, not applied: nothing is written into a segment without the translator choosing to
          insert it. Concordance search finds how a phrase was rendered elsewhere in the
          project&rsquo;s history.
        </p>
        <CaptureBlock
          capture={CAPTURES.C05}
          note="Source and target side by side, with a 101% context match from the same document and a review badge on the second revision."
        />
      </section>

      <section className="vc-product-section">
        <h2 className="vc-product-h2">Where the boundary is</h2>
        <p className="vc-product-body">
          Translation is not the whole of delivery. Approval, packaging and signing belong to the
          project and to the organisation accountable for it, not to the individual who translated
          the work. A translator cannot sign a delivery. That is deliberate: the signature is a
          statement by the party that accepts responsibility for the document.
        </p>
        <Related
          onNavigate={onNavigate}
          links={[
            { to: "/platform/translation-production", label: "Translation production" },
            { to: "/platform/translation-memory", label: "Translation memory" },
            { to: "/platform/review", label: "Review and approval" },
          ]}
        />
      </section>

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
  </div>
);

/* ── Institutions and public bodies ─────────────────────────────────────────── */

export const InstitutionsPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="vc-product-page">
    <div className="vc-container">
      <div className="vc-product-head">
        <p className="vc-product-eyebrow">Who it is for · Institutions and public bodies</p>
        <h1 className="vc-product-h1">A delivery you can check, not one you have to trust.</h1>
        <p className="vc-product-lede">
          An institution that issues, files or relies on translated documents has a problem that
          ordinary translation tools do not answer: a year later, someone has to be able to establish
          what was delivered, who approved it, and whether the copy in front of them is the copy that
          was signed.
        </p>
      </div>

      <section className="vc-product-section">
        <h2 className="vc-product-h2">The question a recipient actually asks</h2>
        <p className="vc-product-body">
          A signature is not a language-quality assessment; that judgement belongs to review and
          remains distinct. The integrity question is whether the files match the delivery record.
          Every package records per-file digests and an archive hash. Where a signing authority is
          configured, an attestation binds that information to an identified key; otherwise the
          delivery is explicitly unsigned.
        </p>
        <CaptureBlock
          capture={CAPTURES.C17}
          note="The delivery Attestation panel: package reference, per-file SHA-256 digests, the archive hash, signature status and the signing key identifier."
        />
      </section>

      <section className="vc-product-section">
        <h2 className="vc-product-h2">Approval is a record, not a conversation</h2>
        <p className="vc-product-body">
          Delivery cannot proceed on a document that has not been approved. The approval carries the
          reviewer&rsquo;s name, the time and their written basis, attached to the revision they
          actually read. A document that was edited after approval is not the document that was
          approved, and the lifecycle distinguishes the two states.
        </p>
        <CaptureBlock
          capture={CAPTURES.C09}
          note="The decision row: approved by a named reviewer, with the basis recorded against the document revision."
        />
      </section>

      <section className="vc-product-section">
        <h2 className="vc-product-h2">Verification without an account</h2>
        <p className="vc-product-body">
          The recipient does not need a VeritasCAT account to check a delivery. The package is
          delivered with its digests and its attestation; the verification process is documented and
          uses standard tooling. What verification proves — and what it does not prove — is stated on
          the verification page rather than left to inference.
        </p>
        <Related
          onNavigate={onNavigate}
          links={[
            { to: "/verify", label: "How a delivery is verified" },
            { to: "/platform/delivery", label: "Delivery integrity" },
            { to: "/security", label: "Security and boundaries" },
          ]}
        />
      </section>

      <LimitationBlock
        title="What this page does not claim"
        items={[
          "No certification, accreditation, government approval or audit attestation is claimed. The platform produces its own delivery attestation; it is not a third-party certification.",
          "Not every delivery is signed. A package is signed when the deployment has a signing key configured; otherwise it is delivered unsigned, and the interface says so rather than implying a signature exists.",
          "Signing proves integrity and origin of the package. It does not prove that the translation is correct, nor that the recipient is legally entitled to rely on it.",
          "Signature status, key identification and failure behaviour are documented on the verification page. Read that page before relying on a delivery for an accountable process.",
        ]}
      />
    </div>
  </div>
);
