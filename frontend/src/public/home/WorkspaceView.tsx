import React from "react";

/**
 * The VeritasCAT product showcase.
 *
 * This is NOT a decorative dashboard. It is a reconstruction of the workspace the
 * platform actually runs in, built from the anatomy of the real components:
 *
 *   CatEditorView.tsx  — `cat-toolbar` (filename, version badge, locale pair,
 *                        workflow badge, completion + confirmed words, save state),
 *                        `cat-filter-strip`, `cat-split-pane` (SegmentGrid + dock)
 *   SegmentGrid.tsx    — segment ordinal, source and target columns, inline tags,
 *                        status pill, match percentage
 *   RightDock.tsx      — the dock's own tab vocabulary and TM tiers: 101% Context,
 *                        100% Exact, 99% Tag Diff, Fuzzy, named TMs, "Apply".
 *
 * Every capability shown exists in the shipped product and is described on a real
 * feature page. Nothing here is invented: the dock modes map to real panels, the
 * match tiers are the product's own strings, and the QA-vs-MQM distinction is the
 * product's own (deterministic QA findings are separate from human MQM findings).
 *
 * The content is synthetic and labelled as such in two places, because an
 * illustration that can be detached from its caption must still say so itself.
 */

export type DockMode = "matches" | "terminology" | "qa" | "mqm";

export const DOCK_MODES: { id: DockMode; label: string; icon: React.ReactNode }[] = [
  {
    id: "matches",
    label: "Matches",
    icon: (
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <ellipse cx="8" cy="4" rx="5.5" ry="2.2" />
        <path d="M2.5 4v4c0 1.2 2.5 2.2 5.5 2.2s5.5-1 5.5-2.2V4" />
        <path d="M2.5 8v4c0 1.2 2.5 2.2 5.5 2.2s5.5-1 5.5-2.2V8" />
      </svg>
    ),
  },
  {
    id: "terminology",
    label: "Terminology",
    icon: (
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <path d="M3 13V6.5L8 2l5 4.5V13" />
        <path d="M6.2 13V9.4h3.6V13" />
      </svg>
    ),
  },
  {
    id: "qa",
    label: "QA & Export",
    icon: (
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <path d="M8 1.8 13.4 4v4.3c0 3-2.3 5.1-5.4 5.9-3.1-.8-5.4-2.9-5.4-5.9V4L8 1.8Z" />
        <path d="M5.9 7.9 7.4 9.4l2.8-2.9" />
      </svg>
    ),
  },
  {
    id: "mqm",
    label: "MQM",
    icon: (
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <path d="M2.5 13.5V8.2M6.2 13.5V4.6M9.8 13.5V6.6M13.5 13.5V2.6" />
      </svg>
    ),
  },
];

/** The document tree the project rail shows. Generic chapter names, real taxonomy. */
const TREE: { name: string; meta: string; state: "done" | "active" | "hold" }[] = [
  { name: "manual_pump_v4.docx", meta: "EN → FR", state: "active" },
  { name: "safety_notice.docx", meta: "EN → FR", state: "done" },
  { name: "ui_strings.xliff", meta: "EN → FA", state: "done" },
  { name: "installation.json", meta: "EN → PS", state: "hold" },
];

const SEGMENTS: {
  id: string;
  source: string;
  target: string;
  status: "confirmed" | "review" | "draft";
  match: number;
  tier: string;
}[] = [
  {
    id: "042",
    source: "Replace the filter <ph>{0}</ph> housing if the seal <ph>{1}</ph> is compressed or discoloured.",
    target: "Remplacez le boîtier <ph>{0}</ph> du filtre si le joint <ph>{1}</ph> est comprimé ou décoloré.",
    status: "confirmed",
    match: 100,
    tier: "Exact",
  },
  {
    id: "043",
    source: "Torque the cover bolts to <ph>{0}</ph> Nm in the order shown.",
    target: "Serrez les boulons du capot à <ph>{0}</ph> Nm dans l'ordre indiqué.",
    status: "review",
    match: 96,
    tier: "Fuzzy",
  },
  {
    id: "044",
    source: "Do not operate the pump without the inlet strainer fitted.",
    target: "N'utilisez pas la pompe sans la crépine d'aspiration.",
    status: "draft",
    match: 91,
    tier: "Fuzzy",
  },
  {
    id: "045",
    source: "Check the oil level before starting the engine.",
    target: "Vérifiez le niveau d'huile avant de démarrer le moteur.",
    status: "confirmed",
    match: 100,
    tier: "Exact",
  },
  {
    id: "046",
    source: "Store the pump in a dry place above 0 \u00b0C.",
    target: "Entreposez la pompe dans un endroit sec au-dessus de 0 \u00b0C.",
    status: "confirmed",
    match: 98,
    tier: "Fuzzy",
  },
  {
    id: "047",
    source: "Dispose of used seals under local regulations.",
    target: "Éliminez les joints usagés conformément à la réglementation locale.",
    status: "review",
    match: 84,
    tier: "Fuzzy",
  },
];

const TERMS = [
  { src: "seal", tgt: "joint", locale: "fr-FR", state: "approved" },
  { src: "housing", tgt: "boîtier", locale: "fr-FR", state: "approved" },
  { src: "inlet strainer", tgt: "crépine d'aspiration", locale: "fr-FR", state: "approved" },
  { src: "cover bolts", tgt: "boulons du capot", locale: "fr-FR", state: "proposed" },
];

const QA = [
  { rule: "Numbers", detail: "Numeric values match the source", state: "pass" },
  { rule: "Inline tags", detail: "All 2 placeholders placed", state: "pass" },
  { rule: "Terminology", detail: "2 terms applied, 0 deviating", state: "pass" },
  { rule: "Untranslated", detail: "0 empty targets in this document", state: "pass" },
  { rule: "Length", detail: "043 exceeds source by 12%", state: "warn" },
];

const MQM = [
  { cat: "Terminology", weight: "Major", count: 0 },
  { cat: "Accuracy", weight: "Critical", count: 0 },
  { cat: "Fluency", weight: "Minor", count: 1 },
  { cat: "Style", weight: "Minor", count: 0 },
];

/** Inline tags are rendered as the product renders them, inside the text run. */
const renderTagged = (text: string) => {
  const parts = text.split(/(<ph>\{\d+\}<\/ph>)/g);
  return parts.map((part, i) => {
    const m = part.match(/^<ph>(\{\d+\})<\/ph>$/);
    if (m) {
      return (
        <span className="hp-ws__tag" key={i}>
          {m[1]}
        </span>
      );
    }
    return <React.Fragment key={i}>{part}</React.Fragment>;
  });
};

const STATUS_LABEL: Record<string, string> = {
  confirmed: "Confirmed",
  review: "In review",
  draft: "Draft",
};

export const WorkspaceView: React.FC<{
  rows?: number;
  dock?: boolean;
  /** Which dock panel the illustration shows. Chosen by the caller's controls,
   *  because the workspace itself is a picture and cannot hold them. */
  mode?: DockMode;
  active?: string;
}> = ({ rows, dock = true, mode = "matches", active = "043" }) => {
  // 2.5.3 requires the visible label to be part of the accessible name. The row's
  // text IS the label, so no aria-label is synthesised; this hidden phrase only
  // adds the context a screen reader cannot infer from the grid.

  return (
    <div className="hp-ws vc-preview" data-surface="light" role="img" aria-label="Illustration of the VeritasCAT workspace: project rail, bilingual segment grid with translation-memory matches, and a dock with memory, terminology, QA and MQM panels. Synthetic data.">
      <div className="hp-ws__chrome">
        <i aria-hidden="true" />
        <i aria-hidden="true" />
        <i aria-hidden="true" />
        {/* The qualifier sits ON the illustration, not only beside it: an image
            whose own content never says it is synthetic can be detached from its
            caption and still look like a real product screenshot. It is outside
            the aria-hidden decoration so it counts as content. */}
        <span className="hp-ws__stamp">Synthetic data · illustration</span>
      </div>

      {/* ── Toolbar: the real `cat-toolbar`, in the real order ─────────────── */}
      <div className="hp-ws__toolbar">
        <span className="hp-ws__back" aria-hidden="true">
          <svg viewBox="0 0 16 16"><path d="M9.5 3.5 5 8l4.5 4.5" /></svg>
        </span>
        <strong className="hp-ws__file">manual_pump_v4.docx</strong>
        <span className="hp-ws__badge">v4</span>
        <span className="hp-ws__badge hp-ws__badge--info">EN → FR</span>
        <span className="hp-ws__badge hp-ws__badge--wflow">In translation</span>
        <span className="hp-ws__spacer" />
        <span className="hp-ws__meter-inline" aria-hidden="true">
          <i style={{ width: "82%" }} />
        </span>
        <span className="hp-ws__figure">
          <strong>82%</strong> · 980/1,204 words
        </span>
        <span className="hp-ws__save">
          <i aria-hidden="true" /> Saved
        </span>
      </div>

      {/* ── Body: rail · segments · dock ───────────────────────────────────── */}
      <div className="hp-ws__body">
        <nav className="hp-ws__rail" aria-label="Project documents">
          <p className="hp-ws__rail-head">
            Project <strong>PRJ-0417</strong>
          </p>
          <ul className="hp-ws__tree">
            {TREE.map((doc) => (
              <li key={doc.name} className={`hp-ws__doc is-${doc.state}`}>
                <span className="hp-ws__doc-dot" aria-hidden="true" />
                <span className="hp-ws__doc-name">{doc.name}</span>
                <span className="hp-ws__doc-meta">{doc.meta}</span>
              </li>
            ))}
          </ul>
          <div className="hp-ws__rail-foot">
            <span>Segments</span>
            <strong>1,204</strong>
            <span>Confirmed</span>
            <strong>980</strong>
            <span>Leverage</span>
            <strong>38%</strong>
          </div>
        </nav>

        <div className="hp-ws__gridwrap">
          <div className="hp-ws__cols" aria-hidden="true">
            <span>Source · English</span>
            <span>Target · French</span>
          </div>
          <div className="hp-ws__rows">
            {SEGMENTS.slice(0, rows ?? SEGMENTS.length).map((seg) => (
              <div
                key={seg.id}
                className={`hp-ws__row is-${seg.status}${active === seg.id ? " is-active" : ""}`}
              >
                <span className="hp-ws__idx">{seg.id}</span>
                <p className="hp-ws__src">{renderTagged(seg.source)}</p>
                <p className="hp-ws__tgt">{renderTagged(seg.target)}</p>
                <span className="hp-ws__rowstate">
                  <span className={`hp-ws__pill is-${seg.status}`}>{STATUS_LABEL[seg.status]}</span>
                  <span className="hp-ws__match">
                    {seg.match}% <em>{seg.tier}</em>
                  </span>
                </span>
              </div>
            ))}
          </div>
        </div>

        {dock && (
        <aside className="hp-ws__dock">
          {/* Drawn as tabs, not built as a tablist: the whole workspace is one
              labelled illustration, and an image cannot contain operable
              controls. The panels are shown together in the page copy instead. */}
          <div className="hp-ws__dock-tabs">
            {DOCK_MODES.map((d) => (
              <span key={d.id} className={`hp-ws__dock-tab${mode === d.id ? " is-active" : ""}`}>
                {d.icon}
                <span>{d.label}</span>
              </span>
            ))}
          </div>

          <div className="hp-ws__dock-body">
            {mode === "matches" && (
              <div className="hp-ws__matches">
                <p className="hp-ws__dock-title">
                  Translation memory <span>3 matches</span>
                </p>
                <div className="hp-ws__tm">
                  <div className="hp-ws__tm-head">
                    <span className="hp-ws__tier is-exact">100% Exact</span>
                    <span className="hp-ws__tmname">Project TM · writable</span>
                  </div>
                  <p className="hp-ws__tmtext">Serrez les boulons du capot à 12 Nm dans l&apos;ordre indiqué.</p>
                  <span className="hp-ws__apply">Apply</span>
                </div>
                <div className="hp-ws__tm">
                  <div className="hp-ws__tm-head">
                    <span className="hp-ws__tier is-context">101% Context</span>
                    <span className="hp-ws__tmname">Reference TM</span>
                  </div>
                  <p className="hp-ws__tmtext">Serrez les vis du capot à 12 Nm dans l&apos;ordre indiqué.</p>
                  <span className="hp-ws__apply">Apply</span>
                </div>
                <div className="hp-ws__tm">
                  <div className="hp-ws__tm-head">
                    <span className="hp-ws__tier is-fuzzy">96% Fuzzy</span>
                    <span className="hp-ws__tmname">Project TM · writable</span>
                  </div>
                  <p className="hp-ws__tmtext">
                    Serrez les <mark>vis</mark> du capot à 12 Nm dans l&apos;ordre <mark>affiché</mark>.
                  </p>
                  <span className="hp-ws__apply">Apply</span>
                </div>
              </div>
            )}

            {mode === "terminology" && (
              <div className="hp-ws__terms">
                <p className="hp-ws__dock-title">
                  Termbase <span>fr-FR</span>
                </p>
                {TERMS.map((t) => (
                  <div key={t.src} className="hp-ws__term">
                    <span className="hp-ws__term-src">{t.src}</span>
                    <span className="hp-ws__term-arrow" aria-hidden="true">→</span>
                    <span className="hp-ws__term-tgt">{t.tgt}</span>
                    <span className={`hp-ws__term-state is-${t.state}`}>
                      {t.state === "approved" ? "Approved" : "Proposed"}
                    </span>
                  </div>
                ))}
                <p className="hp-ws__dock-note">Concepts carry per-locale terms and are enforced, not suggested.</p>
              </div>
            )}

            {mode === "qa" && (
              <div className="hp-ws__qa">
                <p className="hp-ws__dock-title">
                  Deterministic QA <span>5 checks</span>
                </p>
                {QA.map((q) => (
                  <div key={q.rule} className={`hp-ws__check is-${q.state}`}>
                    <span className="hp-ws__check-mark" aria-hidden="true">
                      {q.state === "pass" ? "✓" : "!"}
                    </span>
                    <span className="hp-ws__check-rule">{q.rule}</span>
                    <span className="hp-ws__check-detail">{q.detail}</span>
                  </div>
                ))}
                <p className="hp-ws__dock-note">Export is gated on these checks. Human findings stay in MQM.</p>
              </div>
            )}

            {mode === "mqm" && (
              <div className="hp-ws__mqm">
                <div className="hp-ws__mqm-head">
                  <span className="hp-ws__mqm-score">
                    92<em>/100</em>
                  </span>
                  <span className="hp-ws__mqm-meta">MQM profile v3</span>
                </div>
                {MQM.map((m) => (
                  <div key={m.cat} className="hp-ws__mqm-row">
                    <span className="hp-ws__mqm-cat">{m.cat}</span>
                    <span className={`hp-ws__mqm-weight is-${m.weight.toLowerCase()}`}>{m.weight}</span>
                    <span className="hp-ws__mqm-count">{m.count}</span>
                  </div>
                ))}
                <p className="hp-ws__dock-note">Categories weighted by severity; adjudication is recorded.</p>
              </div>
            )}
          </div>
        </aside>
        )}
      </div>

      {/* Full-width, as in the product: stage, assignment and delivery stay
          visible whichever dock panel is open. */}
      <div className="hp-ws__statusbar">
        <span className="hp-ws__job">
          <i aria-hidden="true" />
          Job 3 of 5 · Review
        </span>
        <span className="hp-ws__jobbar" aria-hidden="true">
          <i style={{ width: "64%" }} />
        </span>
        <span className="hp-ws__statusbar-end">
          <span>1 reviewer assigned</span>
          <span className="hp-ws__statusbar-sep" aria-hidden="true" />
          <span>Delivery 14 Mar</span>
        </span>
      </div>
    </div>
  );
};
