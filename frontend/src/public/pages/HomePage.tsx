import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES, LimitationBlock } from "../product/Evidence";
import { ProductPlate } from "../product/ProductPlate";
import { ProductTour } from "../home/ProductTour";
import { ArchitectureMap } from "../home/ArchitectureMap";

/**
 * The VeritasCAT homepage — Phase 40.
 *
 * The page is built as a sequence of arguments, not a stack of cards:
 *
 *   01  The category, the product and the claim — in the first viewport
 *   02  What "accountable delivery" decomposes into — an evidence ledger
 *   03  The same record through five moments of the work — a real product tour
 *   04  Where each capability sits — the platform architecture
 *   05  Review as a gate
 *   06  Quality as a computed record
 *   07  Delivery as a verifiable package
 *   08  Arabic-script layout as an engineering concern
 *   09  Three offerings that are genuinely separate
 *   10  The institution, after the capability
 *
 * Every screenshot is the running application on the fictional Meridian demonstration tenant. The
 * explanatory labels around a screenshot are text, not painted into the image. No customer proof,
 * certification, price, uptime or performance figure appears anywhere on the page.
 */

const Arrow = ({ size = 16 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" className="vc-btn__arrow">
    <path
      d="M2.5 8h11M9 3.5 13.5 8 9 12.5"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

const Eyebrow: React.FC<{ children: React.ReactNode; index?: string }> = ({ children, index }) => (
  <p className="p40-eyebrow">
    {index ? <span className="p40-eyebrow__index">{index}</span> : <span className="p40-eyebrow__dot" aria-hidden="true" />}
    <span>{children}</span>
  </p>
);

const SectionHead: React.FC<{
  index?: string;
  label: string;
  title: React.ReactNode;
  id: string;
  copy?: React.ReactNode;
  tone?: "light" | "dark";
}> = ({ index, label, title, id, copy, tone = "light" }) => (
  <div className={`p40-section-head${tone === "dark" ? " p40-section-head--dark" : ""}`}>
    <Eyebrow index={index}>{label}</Eyebrow>
    <h2 className="p40-section-title" id={id}>
      {title}
    </h2>
    {copy ? <div className="p40-section-copy">{copy}</div> : null}
  </div>
);

/* ── 1. Hero ──────────────────────────────────────────────────────────────── */

const Hero: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-hero p40-hero" aria-labelledby="hp3-hero-title">
    <div className="p40-hero__atmosphere" aria-hidden="true">
      <span className="p40-hero__orb" />
      <span className="p40-hero__rule p40-hero__rule--one" />
      <span className="p40-hero__rule p40-hero__rule--two" />
    </div>
    <div className="vc-container p40-hero__grid">
      <div className="p40-hero__copy">
        <p className="hp3-hero__eyebrow p40-hero__eyebrow">
          <span className="hp3-hero__mark" aria-hidden="true" />
          Enterprise CAT &amp; translation management
        </p>
        <h1 className="hp3-hero__title p40-hero__title" id="hp3-hero-title">
          Translation management, built for <em>accountable delivery.</em>
        </h1>
        <p className="hp3-hero__lede p40-hero__lede">
          VeritasCAT is the CAT and translation management platform from the Translation Management
          Unit of Afghan Notary Public. Translation, review, terminology, quality and delivery share
          one controlled environment — so the work, the decisions and the delivered package refer to
          the same record.
        </p>
        <div className="hp3-hero__actions p40-hero__actions">
          <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent vc-btn--lg">
            Explore the platform <Arrow />
          </PublicLink>
          <a href="#product-tour" className="vc-btn vc-btn--ghost-on-dark vc-btn--lg">
            See the product tour <span aria-hidden="true">↓</span>
          </a>
        </div>
        <div className="p40-hero__meta">
          <span className="p40-hero__meta-item">
            <span className="p40-hero__meta-mark" aria-hidden="true" />
            Built by TMU · Afghan Notary Public
          </span>
          <PublicLink to="/verify" onNavigate={onNavigate} className="p40-hero__meta-link">
            How a delivery is verified <Arrow size={13} />
          </PublicLink>
          <PublicLink to="/services" onNavigate={onNavigate} className="p40-hero__meta-link">
            TMU managed services <Arrow size={13} />
          </PublicLink>
        </div>
      </div>

      <div className="p40-hero__product">
        <div className="p40-hero__product-label" aria-hidden="true">
          <span>01 / THE WORK</span>
          <span>LIVE PRODUCT RECORD</span>
        </div>
        <ProductPlate
          capture={CAPTURES.C05}
          crop="hero"
          chrome
          chromeLabel="app.veritascat.com · CAT translation editor · demonstration workspace"
          annotations={[
            { label: "101%", detail: "context match", place: "tr", tone: "cyan" },
            { label: "r2 · REV", detail: "reviewed revision", place: "bl", tone: "green" },
          ]}
          note="German is paired against its English source segment by segment. The memory offers a context match from the same document, and the segment carries a second-revision review badge."
        />
        <div className="p40-hero__product-foot">
          <span>Segment grid · translation memory · approved terminology</span>
          <span className="p40-hero__scroll">Scroll to inspect <span aria-hidden="true">↓</span></span>
        </div>
      </div>
    </div>

    <div className="p40-hero__rail">
      <div className="vc-container p40-hero__rail-grid">
        <div className="p40-hero__rail-item">
          <span className="p40-hero__rail-kicker">Category</span>
          <strong>Enterprise CAT &amp; TMS</strong>
          <span>One environment for the whole production record.</span>
        </div>
        <div className="p40-hero__rail-item">
          <span className="p40-hero__rail-kicker">Editor</span>
          <strong>Revision-aware</strong>
          <span>Every segment carries its own history and review state.</span>
        </div>
        <div className="p40-hero__rail-item">
          <span className="p40-hero__rail-kicker">Delivery</span>
          <strong>Evidence at handover</strong>
          <span>Hashed packages, immutable state, conditional attestation.</span>
        </div>
        <div className="p40-hero__rail-item">
          <span className="p40-hero__rail-kicker">Foundation</span>
          <strong>Institutional</strong>
          <span>Software developed and operated by TMU.</span>
        </div>
      </div>
    </div>
  </section>
);

/* ── 2. The claim, decomposed ─────────────────────────────────────────────── */

const CLAIMS: Array<{ n: string; title: string; body: string; to: string; link: string; tag: string }> = [
  {
    n: "01",
    title: "A revision for every segment",
    body:
      "Edits create a new revision instead of overwriting the last one. The editor shows which revision is in front of you and whether a reviewer has passed it.",
    to: "/platform/translation-production",
    link: "Translation production",
    tag: "Production",
  },
  {
    n: "02",
    title: "A decision for every review",
    body:
      "Approval, rejection and return are recorded against the revision with the reviewer, the time and a written basis. Delivery checks for that record.",
    to: "/platform/review",
    link: "Review and approval",
    tag: "Control",
  },
  {
    n: "03",
    title: "A rule and a location for every finding",
    body:
      "Quality findings are computed against the source and the approved termbase. Each one names its rule, severity and the segment it applies to.",
    to: "/platform/quality",
    link: "Quality assurance",
    tag: "Control",
  },
  {
    n: "04",
    title: "A package that can be checked",
    body:
      "A delivery records a digest per file, an archive hash and an immutable history. Where signing is configured, an attestation binds those contents to a named key.",
    to: "/platform/delivery",
    link: "Delivery integrity",
    tag: "Evidence",
  },
];

const ClaimSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section hp3-section--paper p40-proof" aria-labelledby="hp3-claim-title">
    <div className="vc-container p40-proof__grid">
      <div className="p40-proof__intro">
        <Eyebrow index="01">The claim, decomposed</Eyebrow>
        <h2 className="p40-section-title" id="hp3-claim-title">
          Accountable delivery is four specific records.
        </h2>
        <p className="p40-proof__lede">
          &ldquo;Accountable&rdquo; is not a tone of voice. Here it is a set of things the system
          keeps: a revision, a decision, a located finding and a package that can be checked. Each
          one can be inspected on its own page.
        </p>
        <div className="p40-proof__seal" aria-hidden="true">
          <span>THE RECORD</span>
          <strong>R</strong>
          <span>CONTROLLED · TRACEABLE</span>
        </div>
      </div>

      <ol className="p40-proof__list">
        {CLAIMS.map((claim) => (
          <li className="p40-proof__row" key={claim.n}>
            <span className="p40-proof__n">{claim.n}</span>
            <div className="p40-proof__body">
              <div className="p40-proof__heading">
                <h3>{claim.title}</h3>
                <span className="p40-proof__tag">{claim.tag}</span>
              </div>
              <p>{claim.body}</p>
              <PublicLink to={claim.to} onNavigate={onNavigate} className="p40-text-link">
                {claim.link} <Arrow size={13} />
              </PublicLink>
            </div>
          </li>
        ))}
      </ol>
    </div>
  </section>
);

/* ── 3. Product tour ──────────────────────────────────────────────────────── */

const TourSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p40-section p40-tour-section" aria-labelledby="p40-tour-title" id="product-tour">
    <div className="vc-container">
      <div className="p40-tour-section__head">
        <SectionHead
          index="02"
          label="Product tour · one record, five moments"
          title={
            <>
              Follow the work from <em>intake to attestation.</em>
            </>
          }
          id="p40-tour-title"
        />
        <div className="p40-tour-section__aside">
          <p>
            Five chapters from the running application. The data is a seeded demonstration tenant;
            the state transitions, findings, decisions and attestation are the product&rsquo;s own.
          </p>
          <span className="p40-tour-section__note">Use the tabs or arrow keys to move through the record.</span>
        </div>
      </div>
      <ProductTour onNavigate={onNavigate} />
    </div>
  </section>
);

/* ── 4. Architecture ──────────────────────────────────────────────────────── */

const ArchitectureSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p40-section p40-arch-section" id="architecture" aria-labelledby="p40-arch-title">
    <div className="vc-container">
      <div className="p40-arch-section__intro">
        <SectionHead
          index="03"
          label="Platform architecture"
          title={
            <>
              Four layers. <em>One shared record.</em>
            </>
          }
          id="p40-arch-title"
        />
        <div className="p40-arch-section__copy">
          <p>
            A review decision is not copied into a delivery tool, and a completion figure is not
            rebuilt from a summary. Production, control, evidence and assurance read and write the
            same project record.
          </p>
          <p>
            Workflow and delivery checks read the same record as the editor. That is the
            architectural difference — and it is why an audit question can be answered from the
            record rather than from someone&rsquo;s recollection of it.
          </p>
          <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--secondary">
            Open the platform overview <Arrow />
          </PublicLink>
        </div>
      </div>
      <ArchitectureMap onNavigate={onNavigate} />
    </div>
  </section>
);

/* ── 5. Review ────────────────────────────────────────────────────────────── */

const ReviewSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section p40-review" aria-labelledby="hp3-review-title">
    <div className="vc-container">
      <div className="p40-review__intro">
        <SectionHead
          index="04"
          label="Review & approval"
          title={
            <>
              Review is a gate. <em>It is not a comment thread.</em>
            </>
          }
          id="hp3-review-title"
        />
        <div className="p40-review__copy">
          <p>
            A reviewer works from a queue scoped to their assignments, with progress, open quality
            findings, pending tracked changes and the latest decision visible before a document is
            opened.
          </p>
          <p>
            When they decide, the decision is recorded against the document revision with their name,
            the time and their written basis. <strong>Delivery depends on that record existing.</strong>{" "}
            A document that has not been approved cannot become a finished deliverable.
          </p>
          <PublicLink to="/platform/review" onNavigate={onNavigate} className="p40-text-link">
            Explore review and approval <Arrow size={14} />
          </PublicLink>
        </div>
      </div>

      <div className="hp3-section__wide p40-review__plate">
        <ProductPlate
          capture={CAPTURES.C09}
          crop="wide"
          chrome
          chromeLabel="app.veritascat.com · review queue · demonstration workspace"
          annotations={[
            { label: "Recorded decision", detail: "approved by a named reviewer", place: "bl", tone: "green" },
            { label: "Delivery gate", detail: "approval precedes packaging", place: "tr" },
          ]}
          note="The highlighted row records an approval by Priya Raman with a written basis, including that terminology was verified. Other rows remain awaiting sign-off; the queue is not presented as complete."
        />
      </div>

      <div className="p40-review__ledger">
        <div>
          <span>Decision</span>
          <strong>Attributed, dated, tied to a revision</strong>
          <p>Not inherited by a later edit, and not inferred from a comment.</p>
        </div>
        <div>
          <span>Tracked changes</span>
          <strong>Resolved rather than silently applied</strong>
          <p>Both translator and reviewer can see what is still pending.</p>
        </div>
        <div>
          <span>Delivery</span>
          <strong>The package checks for approval</strong>
          <p>An unapproved document cannot be packaged as a finished deliverable.</p>
        </div>
      </div>
    </div>
  </section>
);

/* ── 6. Quality ───────────────────────────────────────────────────────────── */

const QualitySection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section hp3-section--dark p40-quality" aria-labelledby="hp3-quality-title">
    <div className="vc-container">
      <div className="p40-quality__grid">
        <div className="p40-quality__copy">
          <SectionHead
            index="05"
            label="Quality assurance"
            title={
              <>
                The platform finds fault with <em>its own output.</em>
              </>
            }
            id="hp3-quality-title"
            tone="dark"
          />
          <p className="p40-body-dark">
            Quality checking is deterministic. Every finding is computed from the translated content
            against the approved termbase and the source file, and every finding carries the rule
            that produced it and the segment it applies to. Linguistic quality — a human evaluation
            against a governed method — is a separate record, and is not shown here because the
            demonstration workspace has no evaluation configured.
          </p>
          <p className="p40-body-dark">
            In the run shown here the German used <em>Lieferant</em> where the approved termbase
            requires <em>Auftragnehmer</em>. The platform reported it beside a numeric mismatch, a
            trailing-whitespace defect and a length-expansion warning.
          </p>

          <div className="p40-finding" aria-label="Example quality finding from the demonstration run">
            <div className="p40-finding__bar">
              <span className="p40-finding__rule">term.missing_preferred</span>
              <span className="p40-finding__sev">Advisory</span>
              <span className="p40-finding__segment">segment 4</span>
            </div>
            <div className="p40-finding__body">
              <span className="p40-finding__target">Lieferant</span>
              <span className="p40-finding__arrow" aria-hidden="true">→</span>
              <span className="p40-finding__approved">Auftragnehmer</span>
            </div>
            <p>Preferred term missing · approved termbase · German (DE)</p>
          </div>

          <p className="p40-quality__caveat">
            A clean automated run is not a claim that the translation is good. It means the rules
            that were run found nothing.
          </p>
          <PublicLink to="/platform/quality" onNavigate={onNavigate} className="p40-text-link p40-text-link--dark">
            How quality is computed <Arrow size={14} />
          </PublicLink>
        </div>

        <div className="p40-quality__plate">
          <ProductPlate
            capture={CAPTURES.C10}
            crop="wide"
            chrome
            chromeLabel="app.veritascat.com · quality assurance · demonstration workspace"
            annotations={[
              { label: "0 blocking", detail: "4 advisory warnings", place: "tr", tone: "amber" },
              { label: "Located", detail: "rule + segment", place: "bl" },
            ]}
            note="A real run against the demonstration project: a non-approved term, a numeric mismatch, a whitespace defect and an expansion warning."
          />
        </div>
      </div>
    </div>
  </section>
);

/* ── 7. Delivery ──────────────────────────────────────────────────────────── */

const DeliveryFacts = [
  {
    title: "Signing is conditional",
    body:
      "Not every delivery is signed. Signing happens when the organisation configures a signing authority. An installation without one never signs, and says so on the delivery.",
  },
  {
    title: "It fails closed",
    body:
      "Where signing is required by policy and no key is configured, the platform refuses to start rather than run in a state that could emit an unsigned package.",
  },
  {
    title: "Delivered is final",
    body:
      "An acknowledged package cannot be edited. Reopening requires a recorded reason and project-management permission, and it is written to the audit trail.",
  },
];

const DeliverySection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section p40-delivery" aria-labelledby="hp3-delivery-title">
    <div className="vc-container">
      <div className="p40-delivery__intro">
        <SectionHead
          index="06"
          label="Delivery integrity"
          title={
            <>
              A signature the recipient can <em>check for themselves.</em>
            </>
          }
          id="hp3-delivery-title"
        />
        <div className="p40-delivery__copy">
          <p>
            A delivery is a package, not an email attachment. It records a SHA-256 for every file, an
            archive hash, the exact source version it came from, and an immutable history of who did
            what to it.
          </p>
          <p>
            Where signing is configured, those contents are bound to an Ed25519 attestation under a
            named key identifier. The recipient fetches the published public key, verifies the
            signature and compares each file&rsquo;s hash. They do not have to take the
            supplier&rsquo;s word for it.
          </p>
        </div>
      </div>

      <div className="p40-delivery__plate">
        <ProductPlate
          capture={CAPTURES.C17}
          crop="wide"
          chrome
          chromeLabel="app.veritascat.com · client handover · delivery attestation"
          annotations={[
            { label: "Signed & verified", detail: "Ed25519 · demo-key-1", place: "tr", tone: "green" },
            { label: "Manifest SHA-256", detail: "fingerprint on the record", place: "bl" },
          ]}
          note="Signed and verified under Ed25519 with key identifier demo-key-1 and schema 1.0. The record also discloses that advisory quality findings were open when the package was produced."
        />
      </div>

      <div className="p40-delivery__chain" aria-label="Recipient verification sequence">
        <div><span>01</span><strong>Receive</strong><p>Package, manifest and attestation.</p></div>
        <div><span>02</span><strong>Fetch key</strong><p>Public key for the named key identifier.</p></div>
        <div><span>03</span><strong>Verify</strong><p>Ed25519 signature over the canonical payload.</p></div>
        <div><span>04</span><strong>Compare</strong><p>Each file&rsquo;s hash against the inventory.</p></div>
      </div>

      <div className="hp3-delivery__facts p40-delivery__facts">
        {DeliveryFacts.map((fact) => (
          <div className="hp3-fact p40-delivery__fact" key={fact.title}>
            <h3 className="hp3-fact__title">{fact.title}</h3>
            <p className="hp3-fact__body">{fact.body}</p>
          </div>
        ))}
      </div>

      <p className="p40-delivery__cta">
        <PublicLink to="/verify" onNavigate={onNavigate} className="vc-btn vc-btn--accent">
          Read the verification process <Arrow />
        </PublicLink>
        <span>What verification proves — and what it does not.</span>
      </p>
    </div>
  </section>
);

/* ── 8. Script and direction ─────────────────────────────────────────────── */

const LANGUAGES = [
  { name: "Dari", tag: "fa-AF", dir: "rtl" as const },
  { name: "Pashto", tag: "ps", dir: "rtl" as const },
  { name: "English", tag: "en", dir: "ltr" as const },
  { name: "Arabic", tag: "ar", dir: "rtl" as const },
  { name: "French", tag: "fr", dir: "ltr" as const },
];

const LanguageSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section p40-language" id="language" aria-labelledby="hp3-language-title">
    <div className="vc-container hp3-lang p40-language__grid">
      <div className="p40-language__copy">
        <Eyebrow index="07">Language expertise</Eyebrow>
        <h2 className="p40-section-title" id="hp3-language-title">
          Script is part of <em>the specification.</em>
        </h2>
        <p className="p40-section-copy">
          Bilingual work here runs between Latin and Arabic-script languages, and the two do not lay
          out the same way. Direction, joining behaviour, line height and the treatment of
          identifiers are engineering problems, not a translation detail to fix at the end.
        </p>

        <div className="hp2-lang__pair p40-language__specimen">
          <p lang="fa-AF" dir="rtl" className="hp2-lang__line hp2-lang__line--rtl">
            {"سند تحویل‌شده"}
            {" چراغ "}
            <bdi dir="ltr">
              <span className="hp2-lang__ident">VeritasCAT</span>
            </bdi>
            {" را با خود دارد."}
          </p>
          <p lang="en" className="hp2-lang__line">
            The identifier <bdi>VeritasCAT</bdi> is isolated inside the right-to-left sentence, so its
            characters keep their own order while the sentence flows around it. Reference numbers and
            file names are isolated the same way — they are never mirrored.
          </p>
        </div>

        <ul className="p40-language__rules">
          <li><span>01</span>Arabic script is never letter-spaced; tracking breaks the cursive joins.</li>
          <li><span>02</span>Directional icons mirror. Identifiers, file names and reference numbers do not.</li>
          <li><span>03</span>Line height is raised for Arabic so diacritics are not clipped.</li>
        </ul>

        <p className="p40-language__network">
          TMU draws on a professional language network for translation, review and specialist
          terminology. That network is the source of the institution&rsquo;s expertise. It is not a
          count of VeritasCAT users, and the list beside it is a capability, not a promise of
          availability.
        </p>

        <PublicLink to="/services" onNavigate={onNavigate} className="vc-btn vc-btn--secondary">
          TMU managed language services <Arrow />
        </PublicLink>
      </div>

      <aside className="p40-language__aside">
        <div className="p40-language__aside-head">
          <span>Working languages</span>
          <span>05 listed</span>
        </div>
        <ul className="p40-language__list">
          {LANGUAGES.map((language) => (
            <li key={language.tag}>
              <span className="hp2-lang__list-name" lang={language.tag} dir={language.dir}>
                {language.name}
              </span>
              <span className="p40-language__tag">{language.tag}</span>
            </li>
          ))}
        </ul>
        <p className="p40-language__note">
          Additional pairs are scoped per project. The demonstration document is English into German,
          so this page does not claim a screenshot as evidence of Arabic-script support. The layout
          specimen above is live text, rendered by the same browser that would render a document.
        </p>
        <div className="p40-language__direction" aria-hidden="true">
          <span dir="ltr">LTR</span>
          <i />
          <span dir="rtl" lang="fa-AF">راست به چپ</span>
        </div>
      </aside>
    </div>
  </section>
);

/* ── 9. Three offerings ───────────────────────────────────────────────────── */

const OfferingsSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-section hp3-section--paper p40-offerings" aria-labelledby="hp3-offerings-title">
    <div className="vc-container">
      <div className="p40-offerings__head">
        <SectionHead
          index="08"
          label="Three ways to work"
          title={
            <>
              Software, managed translation, <em>or both.</em>
            </>
          }
          id="hp3-offerings-title"
        />
        <p className="p40-offerings__lede">
          These are three different offerings with different buyers and different scope. VeritasCAT
          is the software. TMU is the translation unit that uses it. An integrated engagement is both,
          defined in writing.
        </p>
      </div>

      <div className="hp3-offerings p40-offerings__grid">
        <article className="hp3-offering hp3-offering--software p40-offering p40-offering--software">
          <div className="p40-offering__top">
            <p className="hp3-offering__kind">Software</p>
            <span className="p40-offering__number">01</span>
          </div>
          <h3 className="hp3-offering__title">VeritasCAT</h3>
          <p className="hp3-offering__body">
            The platform. Language service providers and enterprise translation teams run their own
            projects, their own linguists and their own terminology inside it. You operate it; TMU
            does not.
          </p>
          <div className="p40-offering__matrix">
            <div><span>You operate</span><strong>The platform</strong></div>
            <div><span>You receive</span><strong>Project and delivery records</strong></div>
          </div>
          <ul className="hp3-offering__list">
            <li>For LSPs managing client work across many projects</li>
            <li>For enterprise teams localising their own content</li>
            <li>For individual translators with granted access</li>
          </ul>
          <PublicLink to="/platform" onNavigate={onNavigate} className="p40-offering__link">
            Explore the platform <Arrow size={13} />
          </PublicLink>
        </article>

        <article className="hp3-offering hp3-offering--service p40-offering p40-offering--service">
          <div className="p40-offering__top">
            <p className="hp3-offering__kind">Managed services</p>
            <span className="p40-offering__number">02</span>
          </div>
          <h3 className="hp3-offering__title">TMU translation services</h3>
          <p className="hp3-offering__body">
            Human translation and project delivery, run by the Translation Management Unit with its
            professional linguist network. You receive translated, reviewed documents; you do not
            operate the platform.
          </p>
          <div className="p40-offering__matrix">
            <div><span>TMU operates</span><strong>The language work</strong></div>
            <div><span>You receive</span><strong>Reviewed deliverables</strong></div>
          </div>
          <ul className="hp3-offering__list">
            <li>Scoped per project, with named translators and reviewers</li>
            <li>Delivered through the same controlled handover</li>
            <li>No software licence involved</li>
          </ul>
          <PublicLink to="/services" onNavigate={onNavigate} className="p40-offering__link">
            TMU translation services <Arrow size={13} />
          </PublicLink>
        </article>

        <article className="hp3-offering hp3-offering--integrated p40-offering p40-offering--integrated">
          <div className="p40-offering__top">
            <p className="hp3-offering__kind">Integrated</p>
            <span className="p40-offering__number">03</span>
          </div>
          <h3 className="hp3-offering__title">Enterprise engagement</h3>
          <p className="hp3-offering__body">
            A possible combined engagement for organisations exploring a governed platform and
            managed language support. Whether the software can be configured for the need, which
            service roles are available, and how responsibilities fit together must be confirmed
            before any commitment.
          </p>
          <div className="p40-offering__matrix">
            <div><span>Scope</span><strong>Platform + service roles</strong></div>
            <div><span>Status</span><strong>Confirmed per engagement</strong></div>
          </div>
          <ul className="hp3-offering__list">
            <li>Platform access and human language work remain distinct components</li>
            <li>Availability, responsibilities and terms are confirmed in writing</li>
            <li>No bundled plan or deployment model is implied</li>
          </ul>
          <PublicLink to="/enterprise-solutions" onNavigate={onNavigate} className="p40-offering__link">
            Integrated solutions <Arrow size={13} />
          </PublicLink>
        </article>
      </div>
    </div>
  </section>
);

/* ── 10. Close ────────────────────────────────────────────────────────────── */

const CloseSection: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp3-close p40-close" aria-labelledby="hp3-close-title">
    <div className="p40-close__atmosphere" aria-hidden="true">
      <span />
      <span />
    </div>
    <div className="vc-container">
      <div className="p40-close__top">
        <div>
          <Eyebrow index="09">Institutional foundation</Eyebrow>
          <h2 className="hp3-close__title p40-close__title" id="hp3-close-title">
            Built by a translation institution, <em>as software it needed itself.</em>
          </h2>
        </div>
        <div className="p40-close__stamp" aria-label="VeritasCAT · Translation Management Unit · Afghan Notary Public">
          <span>TMU</span>
          <i aria-hidden="true" />
          <span>ANP</span>
          <small>Translation technology</small>
        </div>
      </div>

      <div className="p40-close__body">
        <p>
          VeritasCAT was developed by the Translation Management Unit of Afghan Notary Public. The
          institutional context shaped a platform focused on revision history, recorded review and
          delivery evidence rather than file transfer alone.
        </p>
        <p>
          The software is a translation technology platform. TMU-managed services are human language
          work coordinated by the Unit. They are different offerings with different scopes and terms.
        </p>
        <p className="p40-close__distinction">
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

      <div className="p40-close__actions">
        <div>
          <span>Next step</span>
          <strong>See the platform, or talk to the Unit.</strong>
        </div>
        <div className="p40-close__buttons">
          <PublicLink to="/platform" onNavigate={onNavigate} className="vc-btn vc-btn--accent vc-btn--lg">
            Explore the platform <Arrow />
          </PublicLink>
          <PublicLink to="/contact" onNavigate={onNavigate} className="vc-btn vc-btn--ghost-on-dark vc-btn--lg">
            Talk to TMU
          </PublicLink>
        </div>
      </div>
    </div>
  </section>
);

/* ── Page ─────────────────────────────────────────────────────────────────── */

export const HomePage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="hp3 p40-home">
    <Hero onNavigate={onNavigate} />
    <ClaimSection onNavigate={onNavigate} />
    <TourSection onNavigate={onNavigate} />
    <ArchitectureSection onNavigate={onNavigate} />
    <ReviewSection onNavigate={onNavigate} />
    <QualitySection onNavigate={onNavigate} />
    <DeliverySection onNavigate={onNavigate} />
    <LanguageSection onNavigate={onNavigate} />
    <OfferingsSection onNavigate={onNavigate} />
    <CloseSection onNavigate={onNavigate} />
  </div>
);
