import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES, CaptureBlock, HeroCapture, LimitationBlock } from "../product/Evidence";

/**
 * The VeritasCAT homepage — Phase 39.
 *
 * The argument, in order:
 *
 *   1  Hero            what the product is, and the editor itself
 *   2  The claim       four things "accountable delivery" means, each naming its evidence
 *   3  Review          a decision that gates delivery, not a comment thread
 *   4  Quality         the product finding fault with its own output
 *   5  Delivery        a signature the recipient can check, and what happens when it cannot be
 *   6  Three offerings software, managed services, and both
 *   7  Close           the institution, after the capability
 *
 * Two rules, unchanged from Phase 38 and stricter now that there are screenshots to lean on:
 *
 *   · Nothing is claimed that a capture on this page does not show, or that a capability-register
 *     row does not record. Where a claim needs a qualifier, the qualifier is on the page.
 *   · Every image is a screenshot of the running application with fictional demonstration data, and
 *     its caption says so. There are no illustrations of software, no device mock-ups, no stock
 *     photography and no invented customers.
 *
 * The institutional material — ANP, TMU, the two-thousand-linguist network — moves to section 7.
 * It is true and it matters; it is simply not the first thing a buyer of translation software needs
 * to know.
 */

const Arrow = ({ size = 17 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" className="vc-btn__arrow">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const SectionHead: React.FC<{
  index: string;
  label: string;
  title: React.ReactNode;
  id: string;
}> = ({ index, label, title, id }) => (
  <div className="hp3-head">
    <p className="hp3-head__eyebrow">
      <span className="hp3-head__index">{index}</span>
      {label}
    </p>
    <h2 className="hp3-head__title" id={id}>
      {title}
    </h2>
  </div>
);

/* ── 1. Hero ──────────────────────────────────────────────────────────────── */

const Hero: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-hero" aria-labelledby="hp3-hero-title">
    <div className="vc-container">
      <div className="hp3-hero__intro">
        <p className="hp3-hero__eyebrow">
          <span className="hp3-hero__mark" aria-hidden="true" />
          Computer-assisted translation and translation management
        </p>

        <h1 className="hp3-hero__title" id="hp3-hero-title">
          Translation management, built for accountable delivery.
        </h1>

        <p className="hp3-hero__lede">
          VeritasCAT is a CAT and translation management platform for language service providers and
          enterprise translation teams. Translation, review, terminology, quality and delivery run in
          one contained environment — so every segment has a revision, every review has a recorded
          decision, and every delivery can be checked by the people who receive it.
        </p>

        <div className="hp3-hero__actions">
          <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent vc-btn--lg">
            Explore the platform <Arrow />
          </PublicLink>
          <PublicLink to="/verify" onNavigate={onNavigate} className="vc-btn vc-btn--secondary vc-btn--lg">
            How delivery is verified
          </PublicLink>
          <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--secondary vc-btn--lg">
            TMU managed services
          </PublicLink>
        </div>

        <p className="hp3-hero__note">
          Screenshots below are the running application with a fictional demonstration data set.
        </p>
      </div>

      <div className="hp3-hero__product">
        <HeroCapture
          capture={CAPTURES.C05}
          note="German is paired against its English source segment by segment. The translation memory offers a 101% context match from the same document, and the segment carries a second-revision review badge because a reviewer has already passed it."
        />
      </div>
    </div>
  </section>
);

/* ── 2. What accountable delivery means ───────────────────────────────────── */

const CLAIMS: Array<{ n: string; title: string; body: string; to: string; link: string }> = [
  {
    n: "01",
    title: "Every segment carries its own revision",
    body:
      "Edits are versioned at segment level, not at document level. The editor shows which revision you are looking at and whether a reviewer has signed it off.",
    to: "/platform/translation-production",
    link: "Translation production",
  },
  {
    n: "02",
    title: "Every review records a decision",
    body:
      "A reviewer approves, rejects or returns with a written rationale. The decision is attached to the document revision, and delivery waits for it.",
    to: "/platform/review",
    link: "Review and approval",
  },
  {
    n: "03",
    title: "Every finding names its rule and its segment",
    body:
      "Quality findings are computed against the approved termbase and the source file. A finding you cannot locate is a finding you cannot act on.",
    to: "/platform/quality",
    link: "Quality assurance",
  },
  {
    n: "04",
    title: "Every delivery can be verified",
    body:
      "A delivery package records a hash per file and an archive hash. When signing is configured, the contents are bound to an attestation the recipient verifies with a published public key.",
    to: "/platform/delivery",
    link: "Delivery integrity",
  },
];

const ClaimSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section hp3-section--paper" aria-labelledby="hp3-claim-title">
    <div className="vc-container">
      <SectionHead
        index="01"
        label="The claim, decomposed"
        title="Accountable delivery is four specific things."
        id="hp3-claim-title"
      />
      <p className="hp3-lede">
        A project marked complete is not always enough to explain why it is ready. These four
        properties define what accountable delivery means here, and each one is tied to a screen
        you can inspect.
      </p>

      <div className="hp3-claims">
        {CLAIMS.map((c) => (
          <div className="hp3-claim" key={c.n}>
            <span className="hp3-claim__index">{c.n}</span>
            <h3 className="hp3-claim__title">{c.title}</h3>
            <p className="hp3-claim__body">{c.body}</p>
            <PublicLink to={c.to} onNavigate={onNavigate} className="hp3-claim__link">
              {c.link} <Arrow size={13} />
            </PublicLink>
          </div>
        ))}
      </div>
    </div>
  </section>
);

/* ── 3. Review ────────────────────────────────────────────────────────────── */

const ReviewSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section" aria-labelledby="hp3-review-title">
    <div className="vc-container">
      <div className="hp3-review__copy">
          <SectionHead
            index="02"
            label="Review"
            title="Review is a gate. It is not a comment thread."
            id="hp3-review-title"
          />
          <p className="vc-product-body">
            A reviewer works from a queue scoped to what is actually assigned to them, with the
            document&rsquo;s progress, its open quality findings and its pending tracked changes in
            front of them before they open anything.
          </p>
          <p className="vc-product-body">
            When they decide, the decision is recorded against the document revision with their name,
            the time, and their written basis. <strong>Delivery depends on that record existing.</strong>{" "}
            A document that has not been approved cannot be packaged as a finished deliverable.
          </p>
          <p className="vc-product-body">
            This is the difference between a platform that supports review and one that can evidence
            it a year later, when a client asks who signed off a sentence.
          </p>
          <PublicLink to="/platform/review" onNavigate={onNavigate} className="hp3-section__link">
            Review and approval <Arrow size={14} />
          </PublicLink>
      </div>

      {/* Full width, deliberately. The claim on this page is a recorded decision in a specific row;
          at half width that row is unreadable, and an unreadable screenshot proves nothing. */}
      <div className="hp3-section__wide">
        <CaptureBlock
          capture={CAPTURES.C09}
          note="The highlighted row reads: approved by Priya Raman — linguistic review complete, terminology verified."
        />
      </div>
    </div>
  </section>
);

/* ── 4. Quality ───────────────────────────────────────────────────────────── */

const QualitySection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section hp3-section--dark" aria-labelledby="hp3-quality-title">
    <div className="vc-container">
      <div className="hp3-split hp3-split--reverse">
        <div className="hp3-split__copy">
          <SectionHead
            index="03"
            label="Quality"
            title="The platform finds fault with its own output."
            id="hp3-quality-title"
          />
          <p className="vc-product-body hp3-body--on-dark">
            Quality checking is deterministic. Every finding is computed from the translated content
            against the approved termbase and the source file, and every finding carries the rule that
            produced it and the segment it applies to.
          </p>
          <p className="vc-product-body hp3-body--on-dark">
            In the run shown here the German used <em>Lieferant</em> where the approved termbase
            requires <em>Auftragnehmer</em>. The platform reported it as a terminology violation
            beside a numeric mismatch, a trailing-whitespace defect and a length-expansion warning.
          </p>
          <p className="vc-product-body hp3-body--on-dark">
            <strong>Findings are specific, located and occasionally unflattering.</strong> That is what
            makes them worth having.
          </p>
          <PublicLink to="/platform/quality" onNavigate={onNavigate} className="hp3-section__link hp3-section__link--on-dark">
            Quality assurance <Arrow size={14} />
          </PublicLink>
        </div>
        <div className="hp3-split__figure">
          <CaptureBlock capture={CAPTURES.C10} />
        </div>
      </div>
    </div>
  </section>
);

/* ── 5. Delivery ──────────────────────────────────────────────────────────── */

const DeliverySection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section" aria-labelledby="hp3-delivery-title">
    <div className="vc-container">
      <SectionHead
        index="04"
        label="Delivery integrity"
        title="A signature the recipient can check for themselves."
        id="hp3-delivery-title"
      />
      <div className="hp3-delivery__intro">
        <p className="vc-product-body">
          A delivery is a package, not an email attachment. The package records a SHA-256 for every
          file it contains, an archive hash, the exact source document version it was produced from,
          and an immutable history of who did what to it.
        </p>
        <p className="vc-product-body">
          Where an organisation configures signing, the package contents are bound to an Ed25519
          attestation under a named key identifier. The recipient fetches the published public key for
          that identifier, verifies the signature, and compares each file&rsquo;s hash. They do not
          have to take the supplier&rsquo;s word for anything.
        </p>
      </div>

      <div className="hp3-delivery__figure">
        <CaptureBlock
          capture={CAPTURES.C17}
          note="Signed and verified, Ed25519, key identifier demo-key-1, schema version 1.0, with the manifest fingerprint on the record. This delivery also discloses that advisory quality findings were open when it was produced."
        />
      </div>

      <div className="hp3-delivery__facts">
        <div className="hp3-fact">
          <h3 className="hp3-fact__title">Signing is conditional</h3>
          <p className="hp3-fact__body">
            Not every delivery is signed. Signing happens when an organisation configures a signing
            authority. An installation with none never signs, and says so on the delivery rather than
            implying integrity it cannot prove.
          </p>
        </div>
        <div className="hp3-fact">
          <h3 className="hp3-fact__title">It fails closed</h3>
          <p className="hp3-fact__body">
            Where signing is required by policy and no key is configured, the platform refuses to
            start at all rather than run in a state where deliveries could leave unsigned.
          </p>
        </div>
        <div className="hp3-fact">
          <h3 className="hp3-fact__title">Delivered is final</h3>
          <p className="hp3-fact__body">
            An acknowledged package cannot be edited. Reopening a document requires a recorded reason
            and project-management permission, and it is written to the audit trail.
          </p>
        </div>
      </div>

      <p className="hp3-delivery__cta">
        <PublicLink to="/verify" onNavigate={onNavigate} className="vc-btn vc-btn--accent">
          How a recipient verifies a delivery <Arrow />
        </PublicLink>
      </p>
    </div>
  </section>
);

/* ── 6. Script is part of the specification ───────────────────────────────── */

/*
 * This section carries `id="language"` because the header's language marker links to it from every
 * page. It is not a language menu — the public site is English only — it is the answer to "what
 * languages do you work in", and the honest answer has two halves: the pairs the platform is used
 * for, and the fact that Arabic-script layout is engineering, not a translation afterthought.
 *
 * The specimen below is live text, not a picture: it renders in the same browser that would render a
 * real document, so the joining behaviour, the isolation of a Latin identifier and the raised line
 * height are the actual behaviour rather than a claim about it.
 */

const LANGUAGES = [
  { name: "Dari", tag: "fa-AF", dir: "rtl" as const },
  { name: "Pashto", tag: "ps", dir: "rtl" as const },
  { name: "English", tag: "en", dir: "ltr" as const },
  { name: "Arabic", tag: "ar", dir: "rtl" as const },
  { name: "French", tag: "fr", dir: "ltr" as const },
];

const LanguageSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section" id="language" aria-labelledby="hp3-language-title">
    <div className="vc-container hp3-lang">
      <div className="hp3-lang__copy">
        <p className="hp3-head__eyebrow">
          <span className="hp3-head__index">06</span>
          Language expertise
        </p>
        <h2 className="hp3-head__title" id="hp3-language-title">
          Script is part of <em>the specification.</em>
        </h2>
        <p className="hp3-lede">
          Bilingual work here runs between Latin and Arabic-script languages, and the two do not lay out
          the same way. Direction, joining behaviour, line height and the treatment of identifiers are
          engineering problems, not a translation detail to fix at the end.
        </p>

        <div className="hp2-lang__pair">
          <p lang="fa-AF" dir="rtl" className="hp2-lang__line hp2-lang__line--rtl">
            {"\u0633\u0646\u062f \u062a\u062d\u0648\u06cc\u0644\u200c\u0634\u062f\u0647"}
            {" \u0686\u0631\u0627\u063a "}
            <bdi dir="ltr">
              <span className="hp2-lang__ident">VeritasCAT</span>
            </bdi>
            {" \u0631\u0627 \u0628\u0627 \u062e\u0648\u062f \u062f\u0627\u0631\u062f."}
          </p>
          <p lang="en" className="hp2-lang__line">
            The identifier <bdi>VeritasCAT</bdi> is isolated inside the right-to-left sentence, so its
            characters keep their own order while the sentence flows around it. Reference numbers and
            file names are isolated the same way — they are never mirrored.
          </p>
        </div>

        <ul className="hp3-lang__notes">
          <li>Arabic script is never letter-spaced; tracking breaks the cursive joins.</li>
          <li>Directional icons mirror. Identifiers, file names and reference numbers do not.</li>
          <li>Line height is raised for Arabic so diacritics are not clipped.</li>
        </ul>

        <p className="hp3-lang__network">
          TMU draws on a professional language network for translation, review and specialist
          terminology. That network is the source of the institution&rsquo;s expertise. It is not a
          count of VeritasCAT users, and the list above is capability, not a promise of availability.
        </p>

        <p className="hp3-lang__cta">
          <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--secondary">
            TMU managed language services <Arrow />
          </PublicLink>
        </p>
      </div>

      <div className="hp3-lang__aside">
        <h3 className="hp3-lang__list-title">Working languages</h3>
        <ul className="hp3-lang__list">
          {LANGUAGES.map((l) => (
            <li key={l.tag}>
              <span className="hp2-lang__list-name" lang={l.tag} dir={l.dir}>
                {l.name}
              </span>
              <span className="hp3-lang__tag">{l.tag}</span>
            </li>
          ))}
        </ul>
        <p className="hp3-lang__note">
          Additional pairs are scoped per project. The platform&rsquo;s Arabic-script support is not
          evidenced by a screenshot on this page: the demonstration document is English into German,
          and saying otherwise would be a claim this page cannot back.
        </p>
      </div>
    </div>
  </section>
);

/* ── 6. Three ways to work ────────────────────────────────────────────────── */

const OfferingsSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section hp3-section--paper" aria-labelledby="hp3-offerings-title">
    <div className="vc-container">
      <SectionHead
        index="05"
        label="Three ways to work"
        title="Software, managed translation, or both."
        id="hp3-offerings-title"
      />
      <p className="hp3-lede">
        These are three different things and they are bought differently. VeritasCAT is the software.
        TMU is the translation unit that uses it. The integrated offering is both, under one
        engagement.
      </p>

      <div className="hp3-offerings">
        <article className="hp3-offering hp3-offering--software">
          <p className="hp3-offering__kind">Software</p>
          <h3 className="hp3-offering__title">VeritasCAT</h3>
          <p className="hp3-offering__body">
            The platform. Language service providers and enterprise translation teams run their own
            projects, their own linguists and their own terminology inside it. You operate it; TMU
            does not.
          </p>
          <ul className="hp3-offering__list">
            <li>For LSPs managing client work across many projects</li>
            <li>For enterprise teams localising their own content</li>
            <li>For individual translators with granted access</li>
          </ul>
          <PublicLink to="/platform" onNavigate={onNavigate} className="hp3-offering__link">
            Explore the platform <Arrow size={13} />
          </PublicLink>
        </article>

        <article className="hp3-offering hp3-offering--service">
          <p className="hp3-offering__kind">Managed services</p>
          <h3 className="hp3-offering__title">TMU translation services</h3>
          <p className="hp3-offering__body">
            Human translation and project delivery, run by the Translation Management Unit with its
            professional linguist network. You receive translated, reviewed documents; you do not
            operate the platform.
          </p>
          <ul className="hp3-offering__list">
            <li>Scoped per project, with named translators and reviewers</li>
            <li>Delivered through the same controlled handover</li>
            <li>No software licence involved</li>
          </ul>
          <PublicLink to="/services" onNavigate={onNavigate} className="hp3-offering__link">
            TMU translation services <Arrow size={13} />
          </PublicLink>
        </article>

        <article className="hp3-offering hp3-offering--integrated">
          <p className="hp3-offering__kind">Integrated</p>
          <h3 className="hp3-offering__title">Enterprise engagement</h3>
          <p className="hp3-offering__body">
            A possible combined engagement for organisations exploring a governed platform and managed
            language support. Whether the software can be configured for the need, which service roles
            are available, and how responsibilities fit together must be confirmed before any commitment.
          </p>
          <ul className="hp3-offering__list">
            <li>Platform access and human language work remain distinct components</li>
            <li>Availability, responsibilities and terms are confirmed in writing</li>
            <li>No bundled plan or deployment model is implied</li>
          </ul>
          <PublicLink to="/enterprise-solutions" onNavigate={onNavigate} className="hp3-offering__link">
            Integrated solutions <Arrow size={13} />
          </PublicLink>
        </article>
      </div>
    </div>
  </section>
);

/* ── 7. Close ─────────────────────────────────────────────────────────────── */

const CloseSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-close" aria-labelledby="hp3-close-title">
    <div className="vc-container">
      <h2 className="hp3-close__title" id="hp3-close-title">
        Built by a translation institution, as software it needed itself.
      </h2>
      <div className="hp3-close__body">
         <p>
           VeritasCAT was developed by the Translation Management Unit of Afghan Notary Public. The
           institutional context shaped a platform focused on revision history, recorded review and
           delivery evidence rather than a file transfer alone.
         </p>
         <p>
           The software is a translation technology platform. TMU-managed services are human language
           work coordinated by the Unit. They are different offerings with different scopes and terms.
         </p>
         <p className="hp3-close__distinction">
           A combined engagement is a possibility to discuss, not a bundled plan or a promise of
           availability. Any shared scope, operating responsibilities and commercial terms must be
           confirmed before work is agreed.
         </p>
      </div>

      <LimitationBlock
        title="What this page does not claim"
        items={[
          "No customer names, logos, testimonials or case studies. There is no customer evidence published yet, and none is invented here.",
          "No certifications, uptime figures, response times or audit reports. Where those exist they belong on the security page with their scope stated.",
          "No pricing. Software and managed services are scoped separately and neither is self-service.",
          "The screenshots show a demonstration data set, not a client engagement.",
        ]}
      />

      <div className="hp3-close__actions">
        <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent vc-btn--lg">
          Explore the platform <Arrow />
        </PublicLink>
        <PublicLink to="/contact" onNavigate={onNavigate} className="vc-btn vc-btn--secondary vc-btn--lg">
          Talk to TMU
        </PublicLink>
      </div>
    </div>
  </section>
);

/* ── Page ─────────────────────────────────────────────────────────────────── */

export const HomePage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="hp3">
    <Hero onNavigate={onNavigate} />
    <ClaimSection onNavigate={onNavigate} />
    <ReviewSection onNavigate={onNavigate} />
    <QualitySection onNavigate={onNavigate} />
    <DeliverySection onNavigate={onNavigate} />
    <LanguageSection onNavigate={onNavigate} />
    <OfferingsSection onNavigate={onNavigate} />
    <CloseSection onNavigate={onNavigate} />
  </div>
);
