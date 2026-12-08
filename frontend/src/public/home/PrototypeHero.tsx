/**
 * Phase 36.3.2 prototype — the hero and the product-showcase demonstration.
 *
 * ── What this is ───────────────────────────────────────────────────────────
 *
 * A working browser prototype, not a mockup. Both components are real React
 * components running real timers and real state transitions; screenshots of them
 * are a by-product, not the artefact.
 *
 * ── The design problem it solves ───────────────────────────────────────────
 *
 * The reference research (motion-research-36.3.2.md) found one common cause in
 * every motion-led site: the sophistication is in a *coordinated sequence*, not
 * in many small independent animations. Dropbox Dash shows its product as one
 * workspace that visibly changes state; Fight or Flight and Aether1 both build
 * their hero around masked type rather than fades.
 *
 * 36.3.1 did the opposite — dozens of unrelated rises. This file replaces that
 * with two things that are actually choreographed:
 *
 *   1. `PrototypeHero` — a line-masked headline that assembles line by line, and
 *      a workspace panel that boots rather than pops.
 *   2. `ShowcaseStage` — one translation workspace that steps through
 *      Segment → Review → QA → Deliver, on a timer AND under the reader's
 *      control, with each state legible when frozen.
 *
 * ── The two rules that constrain every choice here ────────────────────────
 *
 *   * Nothing is hidden without JS. Every animated element's resting state is
 *     its final state; motion *draws from* an offset, and if the script never
 *     runs the page is complete.
 *   * Nothing moves that the reader did not cause or cannot stop. The showcase
 *     advances on a timer only while it is on screen, pauses on hover and on
 *     focus, and has a permanent pause control. Reduced motion disables the
 *     timer entirely and presents every state as a readable, static frame.
 */

import React from "react";
import { SYNTHETIC_NOTE } from "../Evidence";
import { setupScrollProgress } from "../progress";

/* ────────────────────────────────────────────────────────────────────────────
 * 1. Line-masked type
 * ──────────────────────────────────────────────────────────────────────────*/

/**
 * A headline whose lines rise from behind a clipping edge, in order.
 *
 * The lines are passed as an explicit array rather than measured at runtime.
 * That is deliberate: measuring text and re-splitting on resize is where this
 * technique usually costs layout thrash and where it breaks in a printing or
 * no-JS context. Authoring the line breaks means the markup matches what a
 * browser will actually do at desktop width, and the array is also what the
 * accessible name is built from — one string, in order, not a pile of spans.
 *
 * Each line is `aria-hidden` inside a labelled parent only when the caller wraps
 * it that way; here the lines are ordinary inline content in DOM order, so the
 * reading order is already correct and no repair is needed.
 */
export const MaskedLines: React.FC<{
  lines: React.ReactNode[];
  className?: string;
  /** Delay before the first line, in ms. */
  start?: number;
}> = ({ lines, className, start = 0 }) => (
  <span className={className ? `hp-mask ${className}` : "hp-mask"}>
    {lines.map((line, index) => (
      <span className="hp-mask__line" key={index}>
        <span
          className="hp-mask__inner"
          style={{ ["--hp-line-i" as string]: String(index), ["--hp-line-start" as string]: `${start}ms` }}
        >
          {/* The trailing space is load-bearing. Each line is its own clipped
              block, so visually the space collapses and changes nothing — but
              without it the element's text content concatenates into
              "Bridginglanguages.Connecting the world.", which is what a screen
              reader announces, what the prerendered HTML contains and what a
              crawler indexes. The mask must not break the sentence. */}
          {line}{" "}
        </span>
      </span>
    ))}
  </span>
);

/* ────────────────────────────────────────────────────────────────────────────
 * 2. The hero
 * ──────────────────────────────────────────────────────────────────────────*/

/**
 * The hero prototype.
 *
 * The entrance is a single scheduled sequence expressed as CSS custom properties
 * (`--hp-beat`) rather than a chain of JavaScript timeouts. The reason is the
 * same one the existing `setupHeroSequence` documents: timeouts drift, and each
 * one is a separate main-thread wake-up. Staggering with a custom property lets
 * the compositor own the whole sequence.
 *
 * The beats, in order:
 *   1. the lattice begins to draw      (600 ms)
 *   2. the eyebrow rule extends        (700 ms)
 *   3. headline lines rise, 90 ms apart (700–1150 ms)
 *   4. the lede fades up               (1050 ms)
 *   5. the workspace panel rises       (1150 ms)
 *   6. the panel's own contents boot   (after 1250 ms, see ShowcaseWindow)
 */
export const PrototypeHero: React.FC = () => {
  const ref = React.useRef<HTMLElement>(null);

  /*
   * Scroll-linked depth, and the only scroll-linked behaviour in the prototype.
   *
   * `setupScrollProgress` publishes `--vc-p` (0 → 1) for the hero's travel across
   * the viewport — measured inside a rAF callback, so there is no scroll listener
   * and no work at all while the hero is off screen. CSS maps that value onto
   * *small* transforms: the wash drifts a little, the panel settles a few pixels.
   *
   * It is a read of the reader's scroll position, never a write. Nothing is
   * pinned, nothing snaps, and `--vc-p` defaults to 1 in CSS, so if this never
   * runs the hero renders in its complete state rather than its empty one.
   */
  React.useEffect(() => {
    const root = ref.current;
    if (!root) return;
    const teardownProgress = setupScrollProgress(root);
    return () => teardownProgress();
  }, []);

  return (
  <section
    className="hp-hero2"
    aria-labelledby="hp-hero2-title"
    data-surface="dark"
    data-progress="hero"
    ref={ref}
  >
    <div className="hp-hero2__wash" aria-hidden="true" />
    <div className="vc-container hp-hero2__inner">
      {/* The headline spans the full container. It is the largest object on the
          page and the mask reveal is the page's signature motion, so it must not
          be squeezed into half a grid — at half width the authored lines wrap
          inside their own clip boxes and the choreography collapses into one
          block rise. */}
      <div className="hp-hero2__head">
        <p className="hp-hero2__kicker">
          <span className="hp-hero2__rule" aria-hidden="true" />
          Translation Management Unit · Afghan Notary Public
        </p>

        <h1 id="hp-hero2-title" className="hp-hero2__title">
          <MaskedLines
            lines={[
              <>Bridging</>,
              <>languages.</>,
              <em key="em">Connecting the world.</em>,
            ]}
          />
        </h1>
      </div>

      <div className="hp-hero2__row">
        <div className="hp-hero2__copy">
          <p className="hp-hero2__lede">
            A CAT and translation-management platform for controlled production — paired with
            the professional language services behind it. One institution, three ways to work.
          </p>

          <div className="vc-btn-row hp-hero2__actions">
            <a href="/platform" className="vc-btn vc-btn--accent vc-btn--lg">
              Explore the VeritasCAT platform
            </a>
            <a href="/services" className="vc-btn vc-btn--on-dark vc-btn--lg">
              Explore professional services
            </a>
          </div>
        </div>

        <div className="hp-hero2__stage">
          <ShowcaseWindow />
        </div>
      </div>
    </div>
  </section>
  );
};

/* ────────────────────────────────────────────────────────────────────────────
 * 3. The workspace
 * ──────────────────────────────────────────────────────────────────────────*/

/** The five states the demonstration moves through. Real workflow order. */
const STAGES = ["segment", "translate", "review", "qa", "deliver"] as const;
type Stage = (typeof STAGES)[number];

/** Human names for the five states, used by the tabs and the panel's description. */
const STAGE_LABELS: Record<Stage, string> = {
  segment: "Segment",
  translate: "Translate",
  review: "Review",
  qa: "QA",
  deliver: "Deliver",
};

const STAGE_LABEL: Record<Stage, string> = {
  segment: "Segment",
  translate: "Translate",
  review: "Review",
  qa: "QA",
  deliver: "Deliver",
};

/** Synthetic segments. Illustrative only — labelled as such on the surface. */
const SEGMENTS = [
  {
    id: "042",
    source: "Replace the filter housing if the seal is compressed or discoloured.",
    target: "Remplacez le boîtier du filtre si le joint est comprimé ou décoloré.",
    state: "review",
    confidence: 84,
    note: "Term base match: housing → boîtier",
  },
  {
    id: "043",
    source: "Torque the cover bolts to 12 Nm in the order shown.",
    target: "Serrez les boulons du capot à 12 Nm dans l'ordre indiqué.",
    state: "confirmed",
    confidence: 96,
    note: "100 % match from translation memory",
  },
  {
    id: "044",
    source: "Do not operate the pump without the inlet strainer fitted.",
    target: "N'utilisez pas la pompe sans la crépine d'aspiration.",
    state: "draft",
    confidence: 61,
    note: "QA: terminology not confirmed",
  },
] as const;

type SegmentState = (typeof SEGMENTS)[number]["state"];

const SEGMENT_BADGE: Record<SegmentState, string> = {
  draft: "Draft",
  review: "Needs review",
  confirmed: "Confirmed",
};

/**
 * One translation workspace, shown in the hero.
 *
 * It boots rather than appears: the chrome fades in, then the segment rows come
 * in one at a time, then the rail settles. The whole thing is CSS driven by an
 * `is-booting` class that this component sets on the frame after mount — so the
 * initial server-rendered HTML is the finished state, and a no-JS reader sees a
 * complete, readable panel.
 */
export const ShowcaseWindow: React.FC<{ compact?: boolean }> = ({ compact = false }) => {
  const [booting, setBooting] = React.useState(false);

  React.useEffect(() => {
    const frame = window.requestAnimationFrame(() => setBooting(true));
    return () => window.cancelAnimationFrame(frame);
  }, []);

  return (
    <div
      className={`hp-win${booting ? " is-booting" : ""}${compact ? " hp-win--compact" : ""}`}
      data-surface="light"
    >
      <div className="hp-win__bar">
        <span className="hp-win__dots" aria-hidden="true">
          <i /> <i /> <i />
        </span>
        <span className="hp-win__file">manual_pump_v4.docx</span>
        <span className="hp-win__langs">
          EN <span aria-hidden="true">→</span> FR
        </span>
        <span className="hp-win__badge">Illustration</span>
      </div>

      <div className="hp-win__body">
        <div className="hp-win__rail" aria-hidden="true">
          <p className="hp-win__rail-title">Document</p>
          <ol className="hp-win__rail-list">
            <li>1. Safety</li>
            <li>2. Installation</li>
            <li className="is-current">3. Maintenance</li>
            <li>4. Disposal</li>
          </ol>
          <dl className="hp-win__rail-meta">
            <div>
              <dt>Segments</dt>
              <dd>1,204</dd>
            </div>
            <div>
              <dt>Leverage</dt>
              <dd>38%</dd>
            </div>
          </dl>
        </div>

        <div className="hp-win__grid">
          <p className="hp-win__col-head">Source · English</p>
          <p className="hp-win__col-head">Target · French</p>
          {SEGMENTS.map((seg) => (
            <React.Fragment key={seg.id}>
              <div className="hp-win__src">
                <span className="hp-win__id">{seg.id}</span>
                <p>{seg.source}</p>
              </div>
              <div className={`hp-win__tgt is-${seg.state}`}>
                <p>{seg.target}</p>
                <span className="hp-win__state-row">
                  <span className="hp-win__state">{SEGMENT_BADGE[seg.state]}</span>
                  <span className="hp-win__conf">{seg.confidence}%</span>
                </span>
              </div>
            </React.Fragment>
          ))}
        </div>
      </div>

      <p className="hp-win__note vc-synthetic-note">{SYNTHETIC_NOTE}</p>
    </div>
  );
};

/* ────────────────────────────────────────────────────────────────────────────
 * 4. The showcase stage — one workspace, four labelled states
 * ──────────────────────────────────────────────────────────────────────────*/

/**
 * The product showcase prototype.
 *
 * This is the Dash lesson applied honestly: the product is demonstrated by a
 * single interface that *changes state*, with the state named on screen. It is
 * not a carousel of unrelated screenshots, and it is not a video — the reader can
 * step it themselves.
 *
 * Control model:
 *   * Autoplay advances every 3.4 s, but ONLY while the stage is on screen
 *     (IntersectionObserver) and only while the reader has not paused it.
 *   * Hovering or focusing the stage pauses it, so reading is never interrupted.
 *   * A visible Pause/Play control is permanent, not hover-revealed. Motion the
 *     reader cannot stop is the thing reduced-motion users are protected from;
 *     giving everyone the control is better than only giving it to the people
 *     who set an OS flag.
 *   * `prefers-reduced-motion` disables autoplay outright and the control starts
 *     in the paused state, but every stage remains selectable.
 */
export const ShowcaseStage: React.FC = () => {
  const [stage, setStage] = React.useState<Stage>("segment");
  const [paused, setPaused] = React.useState(false);
  const [inView, setInView] = React.useState(false);
  const [interacting, setInteracting] = React.useState(false);
  const rootRef = React.useRef<HTMLDivElement>(null);

  // Reduced motion: start paused. Read once — an OS preference change mid-session
  // is not worth a listener here, and the control is always available.
  const reduce =
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false;
  const [userPaused, setUserPaused] = React.useState(false);
  const isPaused = reduce || paused || userPaused || interacting || !inView;

  React.useEffect(() => {
    const el = rootRef.current;
    if (!el || typeof IntersectionObserver !== "function") {
      setInView(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => setInView(entries.some((e) => e.isIntersecting)),
      { threshold: 0.35 },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  React.useEffect(() => {
    if (isPaused) return;
    const timer = window.setTimeout(() => {
      setStage((current) => {
        const next = STAGES.indexOf(current) + 1;
        return STAGES[next] ?? STAGES[0];
      });
    }, 3400);
    return () => window.clearTimeout(timer);
  }, [stage, isPaused]);

  const index = STAGES.indexOf(stage);

  return (
    <div
      className="hp-stage"
      /* The stage is an opaque white panel sitting inside a navy section. It has
         to declare that, or the dark-surface text cascade (`[data-surface="dark"]
         span:not([data-surface="light"] *)`) claims the tab labels as on-dark text
         and paints #b7cbd9 on a #f5f8fa rail — 1.57:1, which axe flags as serious
         and a sighted reader simply cannot read. The boundary is the fix. */
      data-surface="light"
      ref={rootRef}
      onMouseEnter={() => setInteracting(true)}
      onMouseLeave={() => setInteracting(false)}
      onFocusCapture={() => setInteracting(true)}
      onBlurCapture={() => setInteracting(false)}
    >
      <div className="hp-stage__head">
        <div className="hp-stage__steps" role="tablist" aria-label="Translation workflow states">
          {STAGES.map((s, i) => (
            <button
              key={s}
              type="button"
              role="tab"
              aria-selected={s === stage}
              aria-controls="hp-stage-panel"
              id={`hp-stage-tab-${s}`}
              className={`hp-stage__step${s === stage ? " is-active" : ""}${i < index ? " is-done" : ""}`}
              onClick={() => {
                setStage(s);
                setUserPaused(true);
              }}
            >
              <span className="hp-stage__step-num">{String(i + 1).padStart(2, "0")}</span>
              <span className="hp-stage__step-label">{STAGE_LABEL[s]}</span>
            </button>
          ))}
        </div>

        <button
          type="button"
          className="hp-stage__toggle"
          aria-pressed={reduce || paused}
          onClick={() => {
            setPaused((p) => !p);
            setUserPaused(false);
          }}
        >
          {paused ? "Play" : "Pause"}
        </button>
      </div>

      {/*
       * A real tab panel, not an image: it belongs to the `tablist` above, and
       * `aria-labelledby` keeps its announcement tied to whichever tab is
       * selected. Its contents are non-interactive illustrations, so the
       * relationship is one-way (tab → panel) exactly as the pattern expects.
       */}
      <div
        className="hp-stage__panel"
        id="hp-stage-panel"
        role="tabpanel"
        aria-labelledby={`hp-stage-tab-${stage}`}
        data-stage={stage}
      >
        {/*
         * The tab panel is the control region; the scene inside it is the
         * illustration. Two different things, so two different roles: the panel
         * belongs to the tablist, and the frame it wraps is a labelled image of
         * a synthetic workspace. Collapsing them into one element would either
         * break the tab relationship or present an illustration as something
         * operable.
         */}
        <div
          className="hp-stage__scene-wrap vc-preview"
          role="img"
          data-surface="light"
          aria-label={`${STAGE_LABELS[stage]} — synthetic illustration of the VeritasCAT workspace`}
        >
          <StageContent stage={stage} />
          {/* The qualifier belongs inside the illustration, not only in the note
              beneath it: an image whose own text does not say it is synthetic is
              an image that can be detached from its caption and still look like
              a real product screenshot. */}
          <span className="hp-stage__stamp">Synthetic data · illustration</span>
        </div>
      </div>

      <p className="hp-stage__note vc-synthetic-note">
        {SYNTHETIC_NOTE} The walkthrough below is a scripted illustration, not a live session.
      </p>
    </div>
  );
};

/** The four panels. Each is a legible static frame; the animation is a transition. */
const StageContent: React.FC<{ stage: Stage }> = ({ stage }) => {
  if (stage === "segment") {
    return (
      <div className="hp-stage__scene">
        <p className="hp-stage__scene-title">Segment the source document</p>
        <p className="hp-stage__scene-lede">
          The file is broken into translatable segments, and each one is matched against
          translation memory and the approved term base before anyone types a word.
        </p>
        <div className="hp-stage__rows">
          {SEGMENTS.map((seg, i) => (
            <div className="hp-stage__row" key={seg.id} style={{ ["--hp-row-i" as string]: String(i) }}>
              <span className="hp-stage__row-id">{seg.id}</span>
              <span className="hp-stage__row-text">{seg.source}</span>
              <span className="hp-stage__row-tag">TM 100%</span>
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (stage === "translate") {
    return (
      <div className="hp-stage__scene">
        <p className="hp-stage__scene-title">Translate with the memory in front of you</p>
        <p className="hp-stage__scene-lede">
          A segment with a memory match opens populated, not blank. The translator edits
          against the previous approved wording, and the provenance of every reused sentence
          stays attached to it.
        </p>
        <div className="hp-stage__compare">
          <div>
            <p className="hp-stage__compare-label">Source · 043</p>
            <p className="hp-stage__compare-text">
              Torque the cover bolts to 12 Nm in the order shown.
            </p>
          </div>
          <div>
            <p className="hp-stage__compare-label">Target · applied from memory</p>
            <p className="hp-stage__compare-text">
              Serrez les boulons du capot à <mark>12 Nm</mark> dans l&apos;ordre indiqué.
            </p>
          </div>
        </div>
        <p className="hp-stage__term">
          <span className="hp-stage__term-badge">Memory</span>
          100% match · approved 14 Mar · project PRJ-0412
        </p>
      </div>
    );
  }

  if (stage === "review") {
    return (
      <div className="hp-stage__scene">
        <p className="hp-stage__scene-title">Review against the term base</p>
        <p className="hp-stage__scene-lede">
          A segment matched by terminology but not confirmed by a reviewer stays in review.
          The match is shown with the term that produced it, so the decision is auditable.
        </p>
        <div className="hp-stage__compare">
          <div>
            <p className="hp-stage__compare-label">Source</p>
            <p className="hp-stage__compare-text">
              Replace the filter <mark>housing</mark> if the seal is compressed.
            </p>
          </div>
          <div>
            <p className="hp-stage__compare-label">Target</p>
            <p className="hp-stage__compare-text">
              Remplacez le <mark>boîtier</mark> du filtre si le joint est comprimé.
            </p>
          </div>
        </div>
        <p className="hp-stage__term">
          <span className="hp-stage__term-badge">Term base</span>
          housing <span aria-hidden="true">→</span> boîtier · approved
        </p>
      </div>
    );
  }

  if (stage === "qa") {
    return (
      <div className="hp-stage__scene">
        <p className="hp-stage__scene-title">Automated QA findings</p>
        <p className="hp-stage__scene-lede">
          Checks run on the assembled document, not segment by segment, because most of the
          failures that matter are relationships: numbers, tags, terminology, omissions.
        </p>
        <ul className="hp-stage__findings">
          <li className="is-pass">
            <span className="hp-stage__finding-mark" aria-hidden="true">✓</span>
            <span>Number formats consistent across 1,204 segments</span>
          </li>
          <li className="is-warn">
            <span className="hp-stage__finding-mark" aria-hidden="true">!</span>
            <span>Terminology: 3 segments use a superseded term</span>
          </li>
          <li className="is-pass">
            <span className="hp-stage__finding-mark" aria-hidden="true">✓</span>
            <span>Inline tags preserved, 0 unbalanced</span>
          </li>
        </ul>
      </div>
    );
  }

  return (
    <div className="hp-stage__scene">
      <p className="hp-stage__scene-title">Delivery record</p>
      <p className="hp-stage__scene-lede">
        What is handed over is a record, not a claim: the package, the reviewer, the QA pass
        and the service window, together on one page.
      </p>
      <dl className="hp-stage__record">
        <div>
          <dt>Package</dt>
          <dd>FR_final_v4.zip · 1,204 segments</dd>
        </div>
        <div>
          <dt>Reviewer</dt>
          <dd>Signed off · 2 passes</dd>
        </div>
        <div>
          <dt>QA</dt>
          <dd>Passed with 3 advisories</dd>
        </div>
        <div>
          <dt>Window</dt>
          <dd>Handover within agreed service window</dd>
        </div>
      </dl>
    </div>
  );
};
