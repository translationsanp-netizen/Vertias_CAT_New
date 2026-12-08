import React from "react";

/**
 * The hero's workspace panel.
 *
 * A hand-built illustration of the CAT editor, sized for the first viewport. It
 * is not `CatEditorPreview` from `ProductPreview.tsx`: that component is ~700px
 * tall, which cannot fit beside the hero copy without being cropped by the fold
 * — the exact defect the 36.3 hero shipped with, where the panel's header row was
 * visible and its content was not.
 *
 * What this panel has to communicate in roughly 380px of height:
 *
 *   * a source segment and its target, side by side, which is what a CAT tool
 *     actually looks like;
 *   * a segment state and a revision, because "controlled process" is the claim;
 *   * evidence that translation memory and terminology are applied, not promised;
 *   * that this is one coherent interface, not a pile of floating cards.
 *
 * Every figure and string in it is invented. The fictional manufacturer, the
 * segment text and the leverage percentages do not correspond to any customer,
 * project or benchmark. The frame states that in visible text and in its
 * accessible name.
 */

interface Row {
  index: string;
  source: string;
  target: string;
  status: "confirmed" | "review" | "draft";
  statusLabel: string;
  match: string;
}

const ROWS: Row[] = [
  {
    index: "042",
    source: "Replace the filter housing if the seal is compressed or discoloured.",
    target: "Remplacez le boîtier du filtre si le joint est comprimé ou décoloré.",
    status: "review",
    statusLabel: "Needs review",
    match: "84%",
  },
  {
    index: "043",
    source: "Torque the cover bolts to 12 Nm in the order shown.",
    target: "Serrez les boulons du capot à 12 Nm dans l'ordre indiqué.",
    status: "confirmed",
    statusLabel: "Confirmed",
    match: "96%",
  },
  {
    index: "044",
    source: "Do not operate the pump without the inlet strainer fitted.",
    target: "",
    status: "draft",
    statusLabel: "Untranslated",
    match: "—",
  },
];

export const WorkbenchPanel: React.FC<{ className?: string }> = ({ className }) => (
  <div
    className={className ? `hp-wb ${className}` : "hp-wb"}
    /* This panel paints its own white ground inside a navy hero. Without the
       light-surface boundary the merged `[data-surface="dark"] span` rules apply
       to every label in it and turn the text pale-on-white (measured 1.38:1).
       `data-surface="light"` is the documented opt-out in the 36.2 stylesheet. */
    data-surface="light"
    role="img"
    aria-label="Illustration of the VeritasCAT CAT editor: a document open with source and target segments, segment states and translation-memory matches. Synthetic data; not a customer project."
  >
    {/* Window chrome. The file name is fictional; `v4` implies a revision, and
        the revision counter in the toolbar is what makes the point that a
        segment rejects a stale write. */}
    <div className="hp-wb__chrome">
      <div className="hp-wb__dots" aria-hidden="true">
        <i /><i /><i />
      </div>
      <span className="hp-wb__file">manual_pump_v4.docx</span>
      <span className="hp-wb__lang" aria-hidden="true">
        EN <span className="hp-wb__lang-arrow">→</span> FR
      </span>
      <span className="hp-wb__badge">Illustration</span>
    </div>

    <div className="hp-wb__body">
      {/* Left rail: document outline. Small, but it is what makes the panel read
          as a document editor rather than a segment list. */}
      <div className="hp-wb__rail" aria-hidden="true">
        <span className="hp-wb__rail-title">Document</span>
        {["1. Safety", "2. Installation", "3. Maintenance", "4. Disposal"].map((item, i) => (
          <span key={item} className={`hp-wb__rail-item${i === 2 ? " is-current" : ""}`}>
            {item}
          </span>
        ))}
        <div className="hp-wb__rail-rule" />
        <span className="hp-wb__rail-meta">
          <span>Segments</span>
          <span>1,204</span>
        </span>
        <span className="hp-wb__rail-meta">
          <span>Leverage</span>
          <span>38%</span>
        </span>
      </div>

      <div className="hp-wb__grid">
        <div className="hp-wb__head" aria-hidden="true">
          <span>Source · English</span>
          <span>Target · French</span>
        </div>

        {ROWS.map((row) => (
          <div key={row.index} className={`hp-wb__row hp-wb__row--${row.status}`}>
            <div className="hp-wb__cell">
              <span className="hp-wb__num" aria-hidden="true">{row.index}</span>
              <p className="hp-wb__source">{row.source}</p>
            </div>
            <div className="hp-wb__cell hp-wb__cell--target">
              {row.target ? (
                <p className="hp-wb__target">{row.target}</p>
              ) : (
                <p className="hp-wb__target hp-wb__target--empty">Awaiting translation</p>
              )}
              <div className="hp-wb__state">
                <span className={`hp-wb__pill hp-wb__pill--${row.status}`}>{row.statusLabel}</span>
                <span className="hp-wb__match">{row.match}</span>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>

    {/* Terminology applied to the visible segment. Two terms, both real French
        equivalents — the panel claims termbase enforcement, so the pair has to
        be plausible. */}
    <div className="hp-wb__terms">
      <span className="hp-wb__terms-label">Termbase</span>
      <span className="hp-wb__term">seal <i aria-hidden="true">→</i> joint</span>
      <span className="hp-wb__term">housing <i aria-hidden="true">→</i> boîtier</span>
      <span className="hp-wb__term hp-wb__term--warn">1 flag</span>
    </div>

    <div className="hp-wb__note">Synthetic data for illustration. Not a customer project.</div>
  </div>
);
