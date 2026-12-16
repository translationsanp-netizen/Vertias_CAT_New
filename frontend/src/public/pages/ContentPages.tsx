import React from "react";
import { ArrowRight, CheckCircle2 } from "lucide-react";
import {
  FEATURE_PAGES,
  PLATFORM_CAPABILITIES,
  SOLUTION_PAGES,
  type FeaturePageContent,
  type SolutionContent,
} from "../content";
import { Breadcrumbs, PublicLink, Section, SectionHead } from "../PublicShell";
import { IntegrationPreview } from "../ProductPreview";
import { CAPTURES, CaptureBlock } from "../product/Evidence";

type Nav = (to: string) => void;

const RelatedLinks: React.FC<{ items: Array<{ label: string; to: string }>; onNavigate: Nav }> = ({
  items,
  onNavigate,
}) => (
  <div className="vc-related">
    <div className="vc-card__title" style={{ marginBottom: 4 }}>
      Related
    </div>
    <div className="vc-related__grid">
      {items.map((item) => (
        <PublicLink key={item.to} to={item.to} onNavigate={onNavigate} className="vc-related__link">
          {item.label}
          <ArrowRight size={14} aria-hidden="true" />
        </PublicLink>
      ))}
    </div>
  </div>
);

const PageHead: React.FC<{
  eyebrow: string;
  title: string;
  lede: string;
  trail: Array<{ label: string; to?: string }>;
  onNavigate: Nav;
}> = ({ eyebrow, title, lede, trail, onNavigate }) => (
  <div className="vc-page-head">
    <div className="vc-container">
      <Breadcrumbs trail={trail} onNavigate={onNavigate} />
      <span className="vc-eyebrow">{eyebrow}</span>
      <h1 className="vc-heading-lg" style={{ maxWidth: 880 }}>
        {title}
      </h1>
      <p className="vc-lede" style={{ marginTop: 18 }}>
        {lede}
      </p>
    </div>
  </div>
);

/* ── Platform ──────────────────────────────────────────────────────────────── */

export const PlatformPage: React.FC<{ onNavigate: Nav }> = ({ onNavigate }) => (
  <>
    <PageHead
      eyebrow="Platform"
      title="An integrated translation-production environment"
      lede="VeritasCAT covers the path a piece of content takes from ingestion to delivered evidence. The capabilities are parts of one system, which is why the state of a job, the quality of the work and the record of its delivery are the same record."
      trail={[{ label: "Home", to: "/" }, { label: "Platform" }]}
      onNavigate={onNavigate}
    />

    <Section>
      <div className="vc-grid vc-grid--2">
        {PLATFORM_CAPABILITIES.map((capability) => (
          <div className="vc-card" key={capability.id}>
            <span className="vc-card__title">{capability.title}</span>
            <span className="vc-card__body">{capability.summary}</span>
            <ul className="vc-card__list">
              {capability.points.map((point) => (
                <li key={point}>{point}</li>
              ))}
            </ul>
            <span className="vc-card__footer">
              <PublicLink to={capability.to} onNavigate={onNavigate} className="vc-link-arrow">
                Details <ArrowRight size={13} aria-hidden="true" />
              </PublicLink>
            </span>
          </div>
        ))}
      </div>
    </Section>

    <Section variant="subtle">
      <SectionHead
        eyebrow="How it fits together"
        title="A single record, read by every role"
        lede="Each role sees a different view of the same underlying state. That is the architectural point: a reviewer's decision, a project manager's stage transition and a client's handover are writes to one model, not messages between three systems."
      />
      <div className="vc-table-wrap">
        <table className="vc-table">
          <caption className="vc-visually-hidden">Roles and the views they work in</caption>
          <thead>
            <tr>
              <th scope="col">Role</th>
              <th scope="col">Works in</th>
              <th scope="col">Records they create</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Translator</td>
              <td>Assigned documents, CAT editor</td>
              <td>Segment targets, revisions, status</td>
            </tr>
            <tr>
              <td>Reviewer</td>
              <td>Review queue, quality evaluation</td>
              <td>Review decisions, quality findings</td>
            </tr>
            <tr>
              <td>Project manager</td>
              <td>Projects, workflow, delivery</td>
              <td>Assignments, stage transitions, packages</td>
            </tr>
            <tr>
              <td>Organisation administrator</td>
              <td>Administration, identity, API platform</td>
              <td>Roles, identity providers, credentials</td>
            </tr>
            <tr>
              <td>Client</td>
              <td>Handover view</td>
              <td>Deliverable acknowledgements</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p className="vc-body" style={{ marginTop: 18, fontSize: 14 }}>
        The boundary is enforced by the application and by the database, not only by which links the navigation
        shows. A client account cannot reach a production view by typing its URL.
      </p>
    </Section>

    <Section>
      <div className="vc-feature-block">
        <div>
          <span className="vc-eyebrow">Document interchange</span>
          <h2 className="vc-heading-lg">Bring the files you already work with</h2>
          <p className="vc-lede" style={{ marginTop: 18 }}>
            The platform ingests and reconstructs the formats a language operation actually receives, rather than
            requiring content to be converted first — which is where fidelity is usually lost.
          </p>
          <ul className="vc-bullets">
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>
                Microsoft Office: DOCX, PPTX, XLSX — with the package reconstructed rather than flattened.
              </span>
            </li>
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>Adobe InDesign IDML and PDF ingestion for source material.</span>
            </li>
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>
                Industry interchange: XLIFF 1.2 and 2.x, MQXLIFF, SDLXLIFF, TXLF and related XML formats.
              </span>
            </li>
            <li>
              <CheckCircle2 size={17} aria-hidden="true" />
              <span>
                Software resources: PO/gettext, RESX, Android strings, Apple .strings/.stringsdict, JSON, YAML,
                Markdown and HTML.
              </span>
            </li>
          </ul>
        </div>
        <div className="vc-feature-block__media">
          <IntegrationPreview />
        </div>
      </div>
    </Section>

    <Section variant="subtle">
      <RelatedLinks
        items={[
          { label: "For language service providers", to: "/solutions/lsp" },
          { label: "For enterprise localization", to: "/solutions/enterprise" },
          { label: "Integrations and API", to: "/integrations" },
        ]}
        onNavigate={onNavigate}
      />
    </Section>
  </>
);

/* ── Solutions ─────────────────────────────────────────────────────────────── */

export const SolutionPage: React.FC<{ content: SolutionContent; onNavigate: Nav }> = ({
  content,
  onNavigate,
}) => {
  const isLsp = content.path === "/solutions/lsp";
  return (
    <>
      <PageHead
        eyebrow={content.eyebrow}
        title={content.title}
        lede={content.lede}
        trail={[
          { label: "Home", to: "/" },
          { label: "Solutions", to: isLsp ? "/solutions/enterprise" : "/solutions/lsp" },
          { label: isLsp ? "Language service providers" : "Enterprise localization" },
        ]}
        onNavigate={onNavigate}
      />

      <Section>
        <SectionHead
          eyebrow="Where the pressure shows up"
          title="The problems worth solving first"
          lede="These are the operational failures that cost a language team the most time, and the ones this platform is built to remove."
        />
        <div className="vc-grid vc-grid--2">
          {content.problems.map((problem) => (
            <div className="vc-card" key={problem.title}>
              <span className="vc-card__title">{problem.title}</span>
              <span className="vc-card__body">{problem.body}</span>
            </div>
          ))}
        </div>
      </Section>

      <Section variant="subtle">
        <div className="vc-feature-block">
          <div>
            <span className="vc-eyebrow">What changes</span>
            <h2 className="vc-heading-lg">The outcome, stated plainly</h2>
            <ul className="vc-bullets" style={{ marginTop: 22 }}>
              {content.outcomes.map((outcome) => (
                <li key={outcome}>
                  <CheckCircle2 size={17} aria-hidden="true" />
                  <span>{outcome}</span>
                </li>
              ))}
            </ul>
          </div>
          <div className="vc-feature-block__media">
            <CaptureBlock
              capture={isLsp ? CAPTURES.C09 : CAPTURES.C12}
              note={
                isLsp
                  ? "A review queue with a recorded, attributed decision; delivery depends on it."
                  : "Report families computed over a defined period and scope, with metric definitions attached."
              }
            />
          </div>
        </div>
      </Section>

      <Section>
        <RelatedLinks items={content.related} onNavigate={onNavigate} />
      </Section>
    </>
  );
};

/* ── Feature pages ─────────────────────────────────────────────────────────── */

const FEATURE_CAPTURES: Record<string, { id: string; note?: string }> = {
  "/features/cat-editor": { id: "C05", note: "The editor on the demonstration project, with a context match and review badge." },
  "/features/translation-memory": { id: "C05", note: "A translation-memory match offered with its score and origin; nothing is applied automatically." },
  "/features/terminology": { id: "C08", note: "Approved concepts with preferred and admitted terms by language." },
  "/features/delivery-reporting": { id: "C17", note: "A signed delivery record; signing is conditional on a configured authority." },
  "/features/quality": { id: "C10", note: "Deterministic findings with rule identifiers and segment locations." },
  "/features/workflow": { id: "C03", note: "Three documents at three stages of one project, each with its own quality gate." },
};

export const FeaturePage: React.FC<{ content: FeaturePageContent; onNavigate: Nav }> = ({
  content,
  onNavigate,
}) => (
  <>
    <PageHead
      eyebrow={content.eyebrow}
      title={content.title}
      lede={content.lede}
      trail={[
        { label: "Home", to: "/" },
        { label: "Capabilities", to: "/platform" },
        { label: content.title },
      ]}
      onNavigate={onNavigate}
    />
    <Section>
      <div className="vc-feature-block" style={{ alignItems: "start" }}>
        <div className="vc-prose">
          {content.sections.map((section, index) => (
            <React.Fragment key={section.heading}>
              {index === 0 ? (
                <h2 style={{ marginTop: 0 }}>{section.heading}</h2>
              ) : (
                <h2>{section.heading}</h2>
              )}
              {section.body.map((paragraph) => (
                <p key={paragraph.slice(0, 40)}>{paragraph}</p>
              ))}
              {section.points && (
                <ul className="vc-bullets" style={{ marginTop: 16, marginBottom: 24 }}>
                  {section.points.map((point) => (
                    <li key={point}>
                      <CheckCircle2 size={17} aria-hidden="true" />
                      <span>{point}</span>
                    </li>
                  ))}
                </ul>
              )}
            </React.Fragment>
          ))}
        </div>
        <div style={{ position: "sticky", top: 108 }}>
          {FEATURE_CAPTURES[content.path] ? (
            <CaptureBlock
              capture={CAPTURES[FEATURE_CAPTURES[content.path].id]}
              note={FEATURE_CAPTURES[content.path].note}
            />
          ) : null}
        </div>
      </div>

      <RelatedLinks items={content.related} onNavigate={onNavigate} />
    </Section>
  </>
);

export const featureContentFor = (path: string): FeaturePageContent | undefined =>
  FEATURE_PAGES.find((page) => page.path === path);

export const solutionContentFor = (path: string): SolutionContent | undefined =>
  SOLUTION_PAGES.find((page) => page.path === path);
