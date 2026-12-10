import React from "react";
import { PublicLink } from "../PublicShell";
import { WorkspaceView } from "./WorkspaceView";

/**
 * The three ways to work.
 *
 * The previous version was three identical rows, each with a heading, a paragraph,
 * four pill labels and a grey skeleton blob. That is precisely the "three ordinary
 * identical cards" the brief rules out, and it also blurred the thing the page is
 * supposed to make obvious: these are three DIFFERENT KINDS of thing, not three
 * tiers of one thing.
 *
 * So each offering gets a different shape, a different ground, a different object
 * and a different internal hierarchy:
 *
 *   A · Platform    — software a team subscribes to and operates itself. Navy.
 *                     Carries the live workspace, because it IS the product.
 *   B · Services    — human work TMU performs. Warm paper, no software chrome at
 *                     all: a project record, the roles, the service lines.
 *   C · Integrated  — the two considered together for one organisation. Split
 *                     figure, the only offering whose object contains both halves.
 *
 * The distinction the page must never blur: the professional network is TMU's
 * source of expertise, not a pool of platform users, and no availability is
 * guaranteed.
 */

const Arrow = ({ size = 16 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" className="hp-offer__arrow">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" />
  </svg>
);

/* ── A · Platform ─────────────────────────────────────────────────────────── */

const PLATFORM_PILLARS = [
  {
    k: "Editor",
    d: "Segment grid, inline tags, revision-aware writes.",
  },
  {
    k: "Memory",
    d: "Leverage measured before the work starts.",
  },
  {
    k: "Quality",
    d: "Versioned MQM frameworks and adjudication.",
  },
  {
    k: "Delivery",
    d: "Stage transitions and handover on record.",
  },
];

const OfferPlatform: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="hp-way hp-way--platform" data-surface="dark" aria-labelledby="hp-way-platform">
    {/*
     * The workspace spans the full panel, below the copy — not a half column.
     *
     * A CAT/TMS window is three panes wide by nature. Squeezed into a 530px
     * column its segment text wrapped a word per line and the whole thing read
     * as broken; a product screenshot that is illegible is worse than none. The
     * copy sits above in two columns and the workspace gets the width it needs.
     */}
    <div className="hp-way__head">
      <div>
        <p className="hp-way__label">
          <span className="hp-way__index">A</span>
          <span className="hp-way__kicker">Subscription software</span>
        </p>
        <h3 className="hp-way__title" id="hp-way-platform">
          VeritasCAT <em>Platform</em>
        </h3>
        <p className="hp-way__claim">
          The workspace your team operates. Editing, memory, terminology, review, quality and delivery
          in one system, with the record held against the project.
        </p>
        <PublicLink to="/platform" onNavigate={onNavigate} className="hp-way__cta">
          Explore the platform <Arrow />
        </PublicLink>
      </div>

      <div>
        <dl className="hp-way__pillars">
          {PLATFORM_PILLARS.map((p) => (
            <div key={p.k}>
              <dt>{p.k}</dt>
              <dd>{p.d}</dd>
            </div>
          ))}
        </dl>

        <div className="hp-way__who">
          <p className="hp-way__who-note">Built for</p>
          <p className="hp-way__who-list">
            Translators · Language-service providers · Agencies · Institutional translation teams
          </p>
        </div>
      </div>
    </div>

    <div
      className="hp-way__object hp-way__object--product"
      role="group"
      aria-label="VeritasCAT editor illustration: bilingual segments with translation-memory matches and a dock. Synthetic data."
    >
      {/* Four rows, not the full six: this is the offering's evidence, and the
          showcase above already showed the workspace whole. */}
      <WorkspaceView rows={4} />
      <p className="hp-way__object-note vc-synthetic-note">Synthetic data · illustration</p>
    </div>
  </section>
);

/* ── B · TMU Professional Translation Services ────────────────────────────── */

const SERVICE_LINES = [
  { n: "01", t: "Translation", d: "General and specialist documents, scoped per project." },
  { n: "02", t: "Certified & official", d: "Requirements considered for the receiving body." },
  { n: "03", t: "Interpretation", d: "Professional meetings and events, subject to availability." },
  { n: "04", t: "Editing & proofreading", d: "Review and refinement shaped to the material." },
  { n: "05", t: "Localisation", d: "Websites and multilingual content for their audience." },
];

const PROJECT_ROLES = [
  { role: "Project manager", does: "Scopes the work, assigns roles, keeps schedule and handover." },
  { role: "Translator", does: "Translates into the target language against termbase and memory." },
  { role: "Reviewer", does: "Checks target against source, records a decision per finding." },
];

const OfferServices: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <article className="hp-way hp-way--services" aria-labelledby="hp-way-services">
    <div className="hp-way__grid hp-way__grid--reverse">
      <div className="hp-way__object hp-way__object--record">
        {/* Deliberately NOT software chrome. This is what the service actually
            produces and how it is governed: a scoped project record. */}
        <div className="hp-rec">
          <div className="hp-rec__head">
            <div>
              <p className="hp-rec__eyebrow">Project record</p>
              <p className="hp-rec__id">PRJ-0417 · Technical manual</p>
            </div>
            <span className="hp-rec__status">Reviewed</span>
          </div>

          <dl className="hp-rec__facts">
            <div>
              <dt>Language pair</dt>
              <dd>English → French</dd>
            </div>
            <div>
              <dt>Volume</dt>
              <dd>1,204 segments</dd>
            </div>
            <div>
              <dt>Review level</dt>
              <dd>Full review</dd>
            </div>
            <div>
              <dt>Handover</dt>
              <dd>Package + record</dd>
            </div>
          </dl>

          <ul className="hp-rec__roles">
            {PROJECT_ROLES.map((r) => (
              <li key={r.role}>
                <strong>{r.role}</strong>
                <span>{r.does}</span>
              </li>
            ))}
          </ul>

          <p className="hp-rec__foot">
            Staffed through TMU&rsquo;s professional network. Specialist and language-pair availability is
            confirmed for each project.
          </p>
        </div>
      </div>

      <div className="hp-way__col">
        <p className="hp-way__label">
          <span className="hp-way__index">B</span>
          <span className="hp-way__kicker">Project-based services</span>
        </p>
        <h3 className="hp-way__title" id="hp-way-services">
          TMU Professional <em>Translation Services</em>
        </h3>
        <p className="hp-way__claim">
          Human language work, managed by the Translation Management Unit: scoped against the material,
          staffed through the professional network, and reviewed before anything is delivered.
        </p>

        <ol className="hp-way__lines">
          {SERVICE_LINES.map((s) => (
            <li key={s.n}>
              <span className="hp-way__line-n">{s.n}</span>
              <span className="hp-way__line-t">{s.t}</span>
              <span className="hp-way__line-d">{s.d}</span>
            </li>
          ))}
        </ol>

        <PublicLink to="/services" onNavigate={onNavigate} className="hp-way__cta">
          Explore professional services <Arrow />
        </PublicLink>
      </div>
    </div>
  </article>
);

/* ── C · Integrated Enterprise Solutions ──────────────────────────────────── */

const OfferEnterprise: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <article className="hp-way hp-way--enterprise" aria-labelledby="hp-way-enterprise">
    <div className="hp-way__grid">
      <div className="hp-way__col">
        <p className="hp-way__label">
          <span className="hp-way__index">C</span>
          <span className="hp-way__kicker">Technology + expertise</span>
        </p>
        <h3 className="hp-way__title" id="hp-way-enterprise">
          Integrated <em>Enterprise Solutions</em>
        </h3>
        <p className="hp-way__claim">
          For organisations whose requirement is neither a subscription nor a single project: the
          platform and managed service capacity considered together, around your own operating
          requirements.
        </p>

        <ul className="hp-way__pairs">
          <li>
            <span className="hp-way__pair-a">Platform</span>
            <span className="hp-way__pair-b">Your team operates it</span>
          </li>
          <li>
            <span className="hp-way__pair-a">Services</span>
            <span className="hp-way__pair-b">TMU delivers the language work</span>
          </li>
          <li>
            <span className="hp-way__pair-a">Together</span>
            <span className="hp-way__pair-b">One pipeline, one record, one accountable unit</span>
          </li>
        </ul>

        <p className="hp-way__caveat">
          Scope and commercial structure are agreed per organisation. Nothing here is a standing offer or a
          published price.
        </p>

        <PublicLink to="/enterprise-solutions" onNavigate={onNavigate} className="hp-way__cta">
          Explore integrated solutions <Arrow />
        </PublicLink>
      </div>

      <div className="hp-way__object hp-way__object--merge">
        {/* The only object on the page that contains BOTH halves, because that is
            the entire proposition of this route. */}
        <div className="hp-merge">
          <div className="hp-merge__half hp-merge__half--tech">
            <p className="hp-merge__tag">Platform</p>
            <p className="hp-merge__title">Controlled production</p>
            <ul>
              <li>Segment state and revision</li>
              <li>Memory and termbase</li>
              <li>QA gates before export</li>
            </ul>
          </div>
          <div className="hp-merge__seam" aria-hidden="true">
            <span>one record</span>
          </div>
          <div className="hp-merge__half hp-merge__half--svc">
            <p className="hp-merge__tag">Services</p>
            <p className="hp-merge__title">Managed delivery</p>
            <ul>
              <li>Scoped by TMU</li>
              <li>Staffed through the network</li>
              <li>Reviewed before handover</li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  </article>
);

export const Offerings: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <>
    <OfferPlatform onNavigate={onNavigate} />
    <OfferServices onNavigate={onNavigate} />
    <OfferEnterprise onNavigate={onNavigate} />
  </>
);
