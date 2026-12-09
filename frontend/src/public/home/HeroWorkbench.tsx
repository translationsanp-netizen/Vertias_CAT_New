import React from "react";

/**
 * HeroWorkbench — the homepage hero's single product demonstration.
 *
 * This replaces the 36.3 `WorkbenchPanel`, which was a static illustration: it
 * showed a finished editor state and never changed. The brief for 36.4 is that
 * the hero carry ONE signature sequence that reads like a real product
 * operation, not a set of floating objects. So the panel here is a real state
 * machine over a real interface, and every beat changes a property that a CAT
 * tool actually has.
 *
 * The anatomy is taken from the shipping editor (`CatEditorView`), not invented:
 *
 *   cat-toolbar   filename · version badge · locale pair (+ RTL flag) ·
 *                 workflow status · completion % · confirmed/total words ·
 *                 save state
 *   document rail outline + segment count + leverage
 *   segment grid  source/target pairs, segment state, TM match
 *   termbase dock applied terms
 *
 * The sequence, once, in ~4.2 s:
 *
 *   beat 0  frame only
 *   beat 1  the source document row enters the file rail
 *   beat 2  segments populate top-to-bottom
 *   beat 3  review resolves on segment 043
 *   beat 4  QA clears, the terminology flag locks
 *   beat 5  completion reaches 100%, delivery state stamps
 *
 * Nothing loops. Reduced motion renders beat 5 (complete) directly, and every
 * value is in the markup so the panel is fully legible with no JS at all.
 *
 * All content is synthetic. The manufacturer, the segments and the percentages
 * correspond to no customer, project or benchmark; the frame says so in visible
 * text and in its accessible name.
 */

const SEGMENTS = [
  {
    index: "042",
    source: "Replace the filter housing if the seal is compressed or discoloured.",
    target: "Remplacez le boîtier du filtre si le joint est comprimé ou décoloré.",
    match: "84%",
  },
  {
    index: "043",
    source: "Torque the cover bolts to 12 Nm in the order shown.",
    target: "Serrez les boulons du capot à 12 Nm dans l'ordre indiqué.",
    match: "96%",
  },
  {
    index: "044",
    source: "Do not operate the pump without the inlet strainer fitted.",
    target: "N'utilisez pas la pompe sans la crépine d'aspiration.",
    match: "91%",
  },
];

export type WorkbenchBeat = 0 | 1 | 2 | 3 | 4 | 5;

interface Props {
  /** 0 → 5. Drives every state change; CSS owns the transitions. */
  beat: WorkbenchBeat;
  className?: string;
}

export const HeroWorkbench: React.FC<Props> = ({ beat, className }) => {
  const reviewed = beat >= 3;
  const qaCleared = beat >= 4;
  const delivered = beat >= 5;
  const segmentsIn = beat >= 2;

  const completion = delivered ? "100%" : reviewed ? 82 : segmentsIn ? 64 : 38;
  const confirmed = delivered ? "1,204" : reviewed ? "980" : segmentsIn ? "754" : "452";
  const fileIn = beat >= 1;

  return (
    <div
      className={className ? `hp-hw ${className}` : "hp-hw"}
      /*
       * The panel paints a white ground inside a navy hero, so it has to declare
       * that boundary or the merged `[data-surface="dark"] span` rules claim
       * every label inside it and leave pale text on white.
       */
      data-surface="light"
      data-beat={beat}
      role="group"
      aria-label="Illustration of the VeritasCAT CAT editor during a translation run, with a document open, source and target segments, review resolved and delivery recorded. Synthetic data; not a customer project."
    >
      {/* ── Toolbar: the real editor's chrome ─────────────────────────────── */}
      <div className="hp-hw__bar">
        <span className="hp-hw__dots" aria-hidden="true"><i /><i /><i /></span>
        <span className="hp-hw__file">manual_pump_v4.docx</span>
        <span className="hp-hw__ver">v4</span>

        <span className="hp-hw__locales">
          <span>EN</span>
          <i aria-hidden="true">→</i>
          <span>FR</span>
        </span>

        <span className={`hp-hw__wstatus${delivered ? " is-done" : ""}`}>
          {delivered ? "Delivered" : reviewed ? "In review" : "In translation"}
        </span>

        <span className="hp-hw__spacer" />

        <span className="hp-hw__save" aria-hidden="true">
          <i /> {delivered ? "Saved" : "Saving…"}
        </span>
      </div>

      {/* ── Run strip: completion + words, which is what an operator watches ── */}
      <div className="hp-hw__run">
        <span className="hp-hw__run-label">Completion</span>
        <span className="hp-hw__meter" aria-hidden="true">
          <i style={{ width: String(typeof completion === "string" ? completion : `${completion}%`) }} />
        </span>
        <span className="hp-hw__run-val">{completion}</span>
        <span className="hp-hw__run-sep" aria-hidden="true" />
        <span className="hp-hw__run-label">Confirmed</span>
        <span className="hp-hw__run-val">{confirmed === "1,204" ? "1,204 / 1,204" : `${confirmed} / 1,204`}</span>
        <span className="hp-hw__run-sep" aria-hidden="true" />
        <span className="hp-hw__run-label">Leverage</span>
        <span className="hp-hw__run-val">38%</span>
      </div>

      <div className="hp-hw__body">
        {/* ── Document rail ───────────────────────────────────────────────── */}
        {/*
         * The rail is a labelled group, not a scroll container. At 390 it wraps
         * onto two rows instead of scrolling, so every chapter name and the
         * filename stay visible without a horizontal gesture — which also means
         * it must NOT be a tab stop: focusing a region that cannot scroll is a
         * dead stop in the tab order.
         */}
        <div className="hp-hw__rail" role="group" aria-label="Document rail">
          <span className="hp-hw__rail-title">Document</span>
          {["1. Safety", "2. Installation", "3. Maintenance", "4. Disposal"].map((item, i) => (
            <span key={item} className={`hp-hw__rail-item${i === 2 ? " is-current" : ""}`}>
              {item}
            </span>
          ))}
          {/* The rail is always this shape. A row that mounts later would change
              the panel's height mid-sequence; instead the space exists from the
              first frame and the beat only decides whether it is lit. */}
          <span
            className="hp-hw__file-row"
            style={{ opacity: fileIn ? 1 : 0 }}
            aria-hidden={!fileIn}
          >
            <i aria-hidden="true" />
            <span className="hp-hw__file-row-text">manual_pump_v4.docx</span>
          </span>
          <div className="hp-hw__rail-rule" />
          <span className="hp-hw__rail-meta"><span>Segments</span><span>1,204</span></span>
          <span className="hp-hw__rail-meta"><span>Matches</span><span>412</span></span>
        </div>

        {/* ── Segment grid ────────────────────────────────────────────────── */}
        <div className="hp-hw__grid">
          <div className="hp-hw__head">
            <span>Source · English</span>
            <span>Target · French</span>
          </div>

          {SEGMENTS.map((seg, i) => {
            const isReviewRow = seg.index === "043";
            const resolved = isReviewRow && reviewed;
            return (
              <div
                key={seg.index}
                className={`hp-hw__row${resolved ? " is-resolved" : ""}`}
                /* Same reasoning as the file row: the rows are always laid out,
                   so the panel cannot resize as they populate. Only their
                   visibility is staged. */
                style={{
                  ["--hw-row" as string]: String(i),
                  opacity: segmentsIn ? 1 : 0,
                }}
                aria-hidden={!segmentsIn}
              >
                <div className="hp-hw__cell">
                  <span className="hp-hw__num" aria-hidden="true">{seg.index}</span>
                  <p className="hp-hw__source">{seg.source}</p>
                </div>
                <div className="hp-hw__cell hp-hw__cell--target">
                  <p className="hp-hw__target">{seg.target}</p>
                  <div className="hp-hw__state">
                    {/* A row exists only once it has populated, so its state is
                        decided by the review beat, never by visibility. */}
                    <span className={`hp-hw__pill ${resolved || !isReviewRow ? "is-ok" : "is-wait"}`}>
                      {resolved || !isReviewRow ? "Confirmed" : "Needs review"}
                    </span>
                    <span className="hp-hw__match">{seg.match}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* ── Termbase dock ─────────────────────────────────────────────────── */}
      <div className="hp-hw__dock">
        <span className="hp-hw__dock-label">Termbase</span>
        <span className="hp-hw__term">seal <i aria-hidden="true">→</i> joint</span>
        <span className="hp-hw__term">housing <i aria-hidden="true">→</i> boîtier</span>
        <span className={`hp-hw__flag${qaCleared ? " is-clear" : ""}`}>
          {qaCleared ? "QA clear" : "1 flag"}
        </span>
      </div>

      {/* The delivery stamp is the sequence's terminal state: it is the one thing
          that appears only at the end, and it is what the whole page is about. */}
      {/* The stamp is the terminal state and the only element that may be absent,
          so it gets a fixed slot rather than appearing into the flow. */}
      <div className="hp-hw__stamp-slot">
        {delivered && (
          <div className="hp-hw__stamp">
            <span className="hp-hw__stamp-mark" aria-hidden="true">✓</span>
            <span>
              <strong>Delivery record written</strong>
              <em>Package · handover · evaluation snapshot</em>
            </span>
          </div>
        )}
      </div>

      <p className="hp-hw__note">Synthetic data for illustration. Not a customer project.</p>
    </div>
  );
};
