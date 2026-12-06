import React from "react";

/**
 * Phase 36.2 — evidence components.
 *
 * The approved direction (A "Institutional Ledger" + B "Evidence at Work") makes one argument visually: that a
 * translation project leaves a record. These are the reusable primitives that argument is built from — a delivery
 * record, a QA finding, a review-stage chain, a progress figure and a document excerpt.
 *
 * Two rules are encoded in the components rather than left to each page:
 *
 *   1. Every figure is synthetic and every instance says so. No component accepts a customer name, a benchmark or
 *      a real project identifier.
 *   2. A "seal" here is a *design element* that labels the record as illustrative. It is not a certification mark,
 *      not an independent verification and not cryptographic proof, and it never renders a claim it cannot
 *      substantiate. There is no attestation capability referenced in these components that the platform does not
 *      have.
 */

/** Visible qualifier required on every synthetic figure. One string, so it cannot drift between pages. */
export const SYNTHETIC_NOTE = "Synthetic data for illustration. Not a customer project.";

export type RecordState = "agreed" | "reviewed" | "adjudicated" | "signed" | "pending";

const STATE_LABEL: Record<RecordState, string> = {
  agreed: "Agreed",
  reviewed: "Reviewed",
  adjudicated: "Adjudicated",
  signed: "Signed",
  pending: "Pending",
};

export interface RecordStep {
  /** Two-digit ordinal shown in the gutter, e.g. "01". */
  index: string;
  label: string;
  state: RecordState;
}

/**
 * A vertical delivery record: the ordered steps a project passes through, each with the state it reached.
 *
 * Rendered as an ordered list so assistive technology announces "list, 4 items" and the ordinal is programmatic
 * rather than a decorative string a screen reader would read out of sequence.
 */
export const DeliveryRecord: React.FC<{
  steps?: RecordStep[];
  reference?: string;
  title?: string;
  /**
   * Heading level for the record's title.
   *
   * The component shipped as an `h3`, which is correct on a page that already has an `h2` above it. In the homepage
   * hero it sits directly under the page `h1`, so an `h3` skips a level. Placing it is the page's decision, so the
   * level is a prop with the previous value as its default.
   */
  titleLevel?: "h2" | "h3" | "h4";
}> = ({
  steps = [
    { index: "01", label: "Scope and quotation agreed", state: "agreed" },
    { index: "02", label: "Translation and revision", state: "reviewed" },
    { index: "03", label: "Linguistic quality evaluated", state: "adjudicated" },
    { index: "04", label: "Package delivered", state: "signed" },
  ],
  reference = "PRJ-0000",
  title = "Delivery record",
  titleLevel: Title = "h3",
}) => (
  <div className="vc-record" data-surface="light">
    <div className="vc-record__head">
      <Title className="vc-record__title">{title}</Title>
      <span className="vc-record__ref">{reference}</span>
    </div>
    <ol className="vc-record__list">
      {steps.map((step) => (
        <li className="vc-record__row" key={step.index}>
          <span className="vc-record__index" aria-hidden="true">
            {step.index}
          </span>
          <span className="vc-record__label">{step.label}</span>
          <span className={`vc-record__state vc-record__state--${step.state}`}>{STATE_LABEL[step.state]}</span>
        </li>
      ))}
    </ol>
    <p className="vc-synthetic-note">{SYNTHETIC_NOTE}</p>
  </div>
);

export interface Finding {
  /** Segment reference, e.g. "S-118". Synthetic. */
  id: string;
  severity: "critical" | "major" | "minor";
  category: string;
  detail: string;
  status: "Open" | "Adjudicated" | "Resolved";
}

/**
 * A single quality finding, as a reviewer would see it.
 *
 * Severity is conveyed by a text label as well as colour, so it survives grayscale printing and colour-blind
 * readers; a red dot alone would not.
 */
export const QaFinding: React.FC<{ finding: Finding }> = ({ finding }) => (
  <li className="vc-finding" data-severity={finding.severity}>
    <div className="vc-finding__head">
      <span className="vc-finding__id">{finding.id}</span>
      <span className="vc-finding__severity">
        {finding.severity}
        <span className="vc-visually-hidden"> severity</span>
      </span>
      <span className="vc-finding__category">{finding.category}</span>
      <span className="vc-finding__status">{finding.status}</span>
    </div>
    <p className="vc-finding__detail">{finding.detail}</p>
  </li>
);

/** The ordered stages of a project, drawn as a chain rather than a row of independent cards. */
export const ReviewStages: React.FC<{
  stages?: string[];
  current?: number;
  label?: string;
}> = ({
  stages = ["Draft", "Review", "Quality", "Delivery"],
  current = 2,
  label = "Project stages",
}) => (
  <ol className="vc-stages" aria-label={label}>
    {stages.map((stage, index) => {
      const state = index < current ? "done" : index === current ? "current" : "todo";
      return (
        <li className="vc-stages__item" key={stage} data-state={state}>
          <span className="vc-stages__dot" aria-hidden="true" />
          <span className="vc-stages__name">{stage}</span>
          <span className="vc-visually-hidden">
            {state === "current" ? " (current stage)" : state === "done" ? " (complete)" : " (not started)"}
          </span>
        </li>
      );
    })}
  </ol>
);

/**
 * A labelled progress figure.
 *
 * Deliberately not animated: a counting-up number implies live data, and these figures are explicitly illustrative.
 */
export const ProgressFigure: React.FC<{ label: string; value: string; hint?: string }> = ({
  label,
  value,
  hint,
}) => (
  <div className="vc-figure">
    <span className="vc-figure__value">{value}</span>
    <span className="vc-figure__label">{label}</span>
    {hint ? <span className="vc-figure__hint">{hint}</span> : null}
  </div>
);

/**
 * A document excerpt with a highlighted passage, used to show what a reviewer actually adjudicates.
 *
 * `mark` is the correct element: it is the HTML semantic for "relevant in the current context", and it announces
 * itself. A coloured span would be colour-only information.
 */
export const EvidenceDocument: React.FC<{
  title?: string;
  revision?: string;
  segments: { index: string; text: string; highlight?: boolean }[];
}> = ({ title = "Project file", revision = "Revision 1", segments }) => (
  <div className="vc-doc" data-surface="light">
    <div className="vc-doc__bar">
      <span>{title}</span>
      <span>{revision}</span>
    </div>
    <ol className="vc-doc__body">
      {segments.map((segment) => (
        <li className="vc-doc__seg" key={segment.index}>
          <span className="vc-doc__index" aria-hidden="true">
            {segment.index}
          </span>
          <p>{segment.highlight ? <mark>{segment.text}</mark> : segment.text}</p>
        </li>
      ))}
    </ol>
    <p className="vc-synthetic-note">{SYNTHETIC_NOTE}</p>
  </div>
);

/**
 * The illustrative record mark.
 *
 * This is a design element that says "this is a record", not a certification badge. It carries an accessible name
 * that says exactly that, so a screen-reader user is not told a document is certified when it is not.
 */
export const RecordMark: React.FC<{ children?: React.ReactNode }> = ({ children = "Record" }) => (
  <div className="vc-mark" role="img" aria-label={`Illustrative record mark: ${children}`}>
    <span className="vc-mark__inner" aria-hidden="true">
      {children}
    </span>
  </div>
);
