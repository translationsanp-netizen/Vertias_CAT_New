import React from "react";
import { PublicLink } from "../PublicShell";
import { EVIDENCE, CaptureBlock, LimitationBlock } from "../product/Evidence";
import { P41Eyebrow } from "../phase41/UI";

/**
 * `/verify` — how a recipient checks a VeritasCAT delivery.
 *
 * This page exists because the platform's strongest claim is not that it delivers, but that a
 * recipient does not have to trust the supplier about what was delivered. A claim like that belongs
 * in documentation, not a marketing badge, so the page is written as documentation: the steps, the
 * exact fields that are signed, the two signing configurations and what each one does, and an
 * explicit statement of what verification does *not* prove.
 *
 * Every statement here was checked against the implementation in Phase 39 Stage 1. Two of them are
 * deliberately unflattering:
 *
 *   · There is no screenshot of a failed signing, because the application refuses to start in the
 *     configuration that would produce one. The page says so rather than implying a runtime error
 *     screen exists.
 *   · An installation with no signing authority never signs, and says so on the delivery. That is
 *     capturable and is captured.
 */

const Section: React.FC<{ id: string; title: string; children: React.ReactNode }> = ({
  id,
  title,
  children,
}) => (
  <section className="vc-product-section" aria-labelledby={id}>
    <h2 className="vc-product-h2" id={id}>
      {title}
    </h2>
    {children}
  </section>
);

export const VerifyPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="vc-product-page p40-doc-page">
    <header className="p41-page-hero p41-verify-hero">
      <div className="vc-container p41-inner">
        <nav className="p41-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink>
          <span aria-hidden="true">/</span>
          <PublicLink to="/library" onNavigate={onNavigate}>Resources</PublicLink>
          <span aria-hidden="true">/</span>
          <span aria-current="page">Verification</span>
        </nav>
        <div className="p41-verify-hero__grid">
          <div>
            <P41Eyebrow dark>Trust · Delivery verification</P41Eyebrow>
            <h1 className="p41-page-hero__title">Verify a delivery.</h1>
            <p className="p41-page-hero__lede">
              A VeritasCAT delivery can be checked by the organisation receiving it, without asking
              the organisation that sent it. This page describes exactly what is signed, how a
              recipient checks it, and what the check does and does not prove.
            </p>
          </div>
          <div className="p41-doc-chain" aria-label="Verification sequence">
            <div><span>01</span><strong>Receive</strong><p>Package and attestation</p></div>
            <div><span>02</span><strong>Fetch key</strong><p>For the named key id</p></div>
            <div><span>03</span><strong>Verify</strong><p>Ed25519 over the payload</p></div>
            <div><span>04</span><strong>Compare</strong><p>Each file&rsquo;s digest</p></div>
          </div>
        </div>
      </div>
    </header>

    <div className="vc-container p40-doc-layout">
      <aside className="p40-doc-toc" aria-label="On this page">
        <span>On this page</span>
        <a href="#verify-what">What a package contains</a>
        <a href="#verify-steps">How to verify</a>
        <a href="#verify-signed">What is signed</a>
        <a href="#verify-conditional">Signing conditions</a>
        <a href="#verify-immutable">Immutability</a>
        <a href="#verify-proves">What it proves</a>
      </aside>
      <div className="p40-doc-body">

      <Section id="verify-what" title="What a delivery package contains">
        <p className="vc-product-body">
          A delivery is a package with a manifest. The manifest records every file in the package, and
          for each one a SHA-256 digest and a size in bytes. The package as a whole carries an archive
          hash. The manifest also records the source document version the translation was produced
          from, so a delivered file can be traced back to the exact source it corresponds to.
        </p>
        <p className="vc-product-body">
          Where an organisation has configured signing, the package additionally contains an
          attestation document, which is itself listed in the inventory.
        </p>
      </Section>

      <Section id="verify-steps" title="How a recipient verifies a signature">
        <p className="vc-product-body">
          Verification needs nothing from VeritasCAT at the time it is performed. The recipient needs
          the attestation, the package, and a public key. The steps are:
        </p>

        <ol className="vc-steps">
          <li className="vc-step">
            <div>
              <h3 className="vc-step__title">Read the key identifier from the attestation</h3>
              <p className="vc-step__body">
                The attestation names the signing key by a <code>key_id</code>, states the algorithm
                (Ed25519), and records the schema version of the attestation document itself. The
                recipient fetches the published public key for that identifier.
              </p>
            </div>
          </li>
          <li className="vc-step">
            <div>
              <h3 className="vc-step__title">Check the signature over the canonical payload</h3>
              <p className="vc-step__body">
                The signed payload is the canonical JSON of the attestation body: the delivery
                reference, revision number, package identifier, source and target locales, document
                count, manifest schema version, the manifest&rsquo;s SHA-256 and the inventory of
                members with their own digests. Verification is Ed25519 over those bytes. A single
                changed field changes the signature input and the check fails.
              </p>
            </div>
          </li>
          <li className="vc-step">
            <div>
              <h3 className="vc-step__title">Confirm the attestation describes this package</h3>
              <p className="vc-step__body">
                The signed delivery reference and revision must match the package the recipient holds.
                An attestation that is valid but belongs to a different delivery is not evidence for
                this one, and is rejected as a mismatch rather than accepted.
              </p>
            </div>
          </li>
          <li className="vc-step">
            <div>
              <h3 className="vc-step__title">Hash each delivered file and compare</h3>
              <p className="vc-step__body">
                Each member&rsquo;s SHA-256 in the inventory is compared against the file the recipient
                actually received. This is the step that catches a file altered after signing,
                deliberately or otherwise.
              </p>
            </div>
          </li>
        </ol>
      </Section>

      <Section id="verify-signed" title="What is signed, precisely">
        <div className="vc-facts">
          <div className="vc-fact">
            <p className="vc-fact__key">Algorithm</p>
            <p className="vc-fact__value">Ed25519, over the canonical JSON encoding of the payload.</p>
          </div>
          <div className="vc-fact">
            <p className="vc-fact__key">Key identification</p>
            <p className="vc-fact__value">
              A <code>key_id</code> string, plus the issuer name. The key itself is never embedded in
              the attestation; it is looked up in the published registry.
            </p>
          </div>
          <div className="vc-fact">
            <p className="vc-fact__key">Delivery identity</p>
            <p className="vc-fact__value">
              Delivery reference, revision number and package identifier.
            </p>
          </div>
          <div className="vc-fact">
            <p className="vc-fact__key">Content identity</p>
            <p className="vc-fact__value">
              The manifest&rsquo;s SHA-256 and size, the summary document&rsquo;s SHA-256 and size, and
              a per-member inventory of paths, digests, sizes and roles.
            </p>
          </div>
          <div className="vc-fact">
            <p className="vc-fact__key">Not signed</p>
            <p className="vc-fact__value">
              The translation&rsquo;s quality, the reviewer&rsquo;s judgement, and the truth of any
              claim about either. Those are recorded elsewhere, as review decisions and quality
              findings, and are separately attributable.
            </p>
          </div>
        </div>
      </Section>

      <Section id="verify-conditional" title="Signing is conditional — and what happens when it is not configured">
        <p className="vc-product-body">
          <strong>Not every delivery is signed.</strong> Signing happens where an organisation has
          configured a signing authority. Two configurations are worth describing plainly, because
          they behave very differently and both are correct.
        </p>

        <div className="vc-facts">
          <div className="vc-fact">
            <p className="vc-fact__key">No signing authority configured</p>
            <p className="vc-fact__value">
              The installation never signs anything. Deliveries still carry per-file digests and an
              archive hash, but no attestation. The recipient-facing record says so explicitly rather
              than leaving a blank where a signature would be, and tells them to verify the archive
              through another channel.
            </p>
          </div>
          <div className="vc-fact">
            <p className="vc-fact__key">Signing required by policy, no key present</p>
            <p className="vc-fact__value">
              The platform refuses to start. Policy validation rejects the configuration with{" "}
              <code>
                TMU_CAT_DELIVERY_ATTESTATION_POLICY=&#39;required&#39; needs a configured signing key
              </code>
              , so there is no running installation in which a delivery could leave unsigned under a
              policy that promised a signature. There is deliberately no screenshot of a signing
              failure, because this configuration cannot reach a delivery attempt.
            </p>
          </div>
          <div className="vc-fact">
            <p className="vc-fact__key">Public key retained, private key retired</p>
            <p className="vc-fact__value">
              An organisation can stop signing with a key while keeping its public half in the
              registry, so packages signed before a rotation remain verifiable.
            </p>
          </div>
        </div>

        <div className="vc-product-figure">
          <CaptureBlock
            capture={EVIDENCE.E01}
            note="A workspace with no signing authority. The product states the delivery is unsigned rather than presenting an attestation that cannot be trusted."
          />
        </div>
      </Section>

      <Section id="verify-immutable" title="Delivered documents are immutable">
        <p className="vc-product-body">
          Once a delivery is acknowledged, the documents in it cannot be edited. An attempt is refused
          with a conflict that names the document, its version and its state, and points at the only
          supported way forward: reopening the document for a controlled revision.
        </p>
        <p className="vc-product-body">
          Reopening requires a written reason and project-management permission, moves the document
          back into translation, and writes an audit event recording the prior state and the person who
          reopened it. Revisions are additive: the delivered revision stays on the record.
        </p>

        <div className="vc-product-figure">
          <CaptureBlock
            capture={EVIDENCE.E02}
            note="An edit refused on an acknowledged document. The refusal is specific about the document, the version and the state, and names the recovery path."
          />
        </div>
      </Section>

      <Section id="verify-proves" title="What verification proves, and what it does not">
        <div className="vc-facts">
          <div className="vc-fact">
            <p className="vc-fact__key">It proves</p>
            <p className="vc-fact__value">
              That the package was assembled by the holder of a specific signing key, that the
              manifest and every listed file are byte-for-byte what was signed, and that the delivery
              reference and revision in the attestation are the ones the recipient holds.
            </p>
          </div>
          <div className="vc-fact">
            <p className="vc-fact__key">It does not prove</p>
            <p className="vc-fact__value">
              That the translation is good, that a reviewer approved it, or that the signing key was
              not misused by its own holder. Those are different questions with different evidence:
              review decisions and quality findings are recorded against the document and are
              attributable to named people.
            </p>
          </div>
          <div className="vc-fact">
            <p className="vc-fact__key">Trust in the key</p>
            <p className="vc-fact__value">
              Verification establishes that the signature matches a key in the registry the recipient
              trusts. Establishing that the registry itself is trustworthy — by pinned key, by
              published endpoint, or by agreement — is the recipient&rsquo;s decision, and this page
              does not make it for them.
            </p>
          </div>
        </div>
      </Section>

      <LimitationBlock
        items={[
          "This page documents a mechanism. It is not a certificate, an audit report or an accreditation, and it establishes no security standard.",
          "There is no online verification tool on this site. No file is uploaded here, and nothing on this page accepts an attestation for checking.",
          "The demonstration screenshots on this site were produced with a demonstration signing key. No production signing authority is implied anywhere.",
          "Key distribution is an operational agreement between the two organisations. This page does not claim a public key transparency log, and none exists.",
        ]}
      />

      <section className="vc-product-section">
        <p className="vc-product-body">
          The verification steps are described at the level of detail needed to implement them
          independently. Organisations doing so should agree the trust path for the public key with
          TMU before relying on it.
        </p>
        <p style={{ marginTop: 18 }}>
          <PublicLink to="/platform/delivery" onNavigate={onNavigate} className="vc-btn vc-btn--accent">
            Delivery integrity in the platform
          </PublicLink>
        </p>
      </section>
      </div>
    </div>
  </div>
);
