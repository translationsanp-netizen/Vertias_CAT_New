import React from "react";

/**
 * Product previews composed from synthetic data.
 *
 * These are hand-built interfaces, not screenshots. Two reasons: a screenshot of a real tenant's workspace would
 * expose tenant data, and a screenshot of a *demo* workspace still implies "this is what you will see" in a way a
 * clearly-labelled illustration does not. Every preview carries a visible label saying the data is synthetic.
 *
 * All content here is invented: a fictional manufacturer, fictional segment text, fictional percentages. No name,
 * figure or claim in this file corresponds to a customer, a benchmark or a delivered project.
 */

const SyntheticNote: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="vc-synthetic-note">{children}</div>
);

/**
 * The frame every synthetic preview is drawn in.
 *
 * Exported so a page that needs a bespoke panel still gets the same `role="img"` labelling, the same
 * `data-surface="light"` boundary and the same visible synthetic-data note, rather than hand-building the wrapper
 * and losing one of the three. A hand-built copy is what produced dark-on-light text on the homepage before this
 * was exported.
 */
export const PreviewFrame: React.FC<{
  label: string;
  children: React.ReactNode;
  note?: string;
  style?: React.CSSProperties;
}> = ({ label, children, note, style }) => (
  // `data-surface="light"` bounds the dark-surface text rules: this panel paints its own white/slate background even
  // when it sits inside a navy hero, so it must not inherit light-on-dark text.
  <div
    className="vc-preview"
    role="img"
    data-surface="light"
    style={style}
    aria-label={`Illustration of the VeritasCAT interface: ${label}`}
  >
    <div className="vc-preview__chrome">
      <div className="vc-preview__dots" aria-hidden="true">
        <span className="vc-preview__dot" />
        <span className="vc-preview__dot" />
        <span className="vc-preview__dot" />
      </div>
      <span className="vc-preview__label">{label}</span>
      <span className="vc-preview__badge">Illustration</span>
    </div>
    {children}
    <SyntheticNote>{note ?? "Synthetic data for illustration. Not a customer project."}</SyntheticNote>
  </div>
);

interface SegmentSpec {
  index: string;
  source: string;
  target: string;
  status: "confirmed" | "attention" | "draft";
  match: string;
  term?: string;
}

const SEGMENTS: SegmentSpec[] = [
  {
    index: "041",
    source: "Operators must verify calibration step 12 before start-up.",
    target: "Les opérateurs doivent vérifier l'étape de calibrage 12 avant le démarrage.",
    status: "confirmed",
    match: "100%",
    term: "calibration → calibrage",
  },
  {
    index: "042",
    source: "Replace the filter housing if the seal is compressed or discoloured.",
    target: "Remplacez le boîtier du filtre si le joint est comprimé ou décoloré.",
    status: "attention",
    match: "84%",
    term: "seal → joint",
  },
  {
    index: "043",
    source: "Torque the bolts to 45 Nm in the sequence shown in Figure 3.",
    target: "Serrez les boulons à 45 Nm dans l'ordre indiqué à la figure 3.",
    status: "confirmed",
    match: "97%",
  },
];

const Segment: React.FC<SegmentSpec> = ({ index, source, target, status, match, term }) => {
  const modifier =
    status === "confirmed" ? " vc-segment--confirmed" : status === "attention" ? " vc-segment--attention" : "";
  return (
    <div className={`vc-segment${modifier}`}>
      <div className="vc-segment__index">{index}</div>
      <div>
        <div className="vc-segment__source">{source}</div>
        <div className="vc-segment__target">{target}</div>
        <div className="vc-segment__footer">
          <span className={`vc-chip ${status === "confirmed" ? "vc-chip--confirmed" : "vc-chip--attention"}`}>
            {status === "confirmed" ? "Confirmed" : "Needs review"}
          </span>
          <span className="vc-chip vc-chip--match">{match} match</span>
          {term && <span className="vc-chip vc-chip--term">{term}</span>}
        </div>
      </div>
    </div>
  );
};

/** The CAT editor preview used on the homepage and the editor page. */
export const CatEditorPreview: React.FC<{ note?: string }> = ({ note }) => (
  <PreviewFrame label="manual_pump_v4.docx · fr-FR · segment view" note={note}>
    <div className="vc-preview__body">
      <div className="vc-preview__toolbar">
        <div className="vc-preview__stat">
          <span className="vc-preview__stat-value">1,204</span>
          <span className="vc-preview__stat-label">Segments</span>
        </div>
        <div className="vc-preview__stat">
          <span className="vc-preview__stat-value">61%</span>
          <span className="vc-preview__stat-label">Confirmed</span>
        </div>
        <div className="vc-preview__stat">
          <span className="vc-preview__stat-value">38%</span>
          <span className="vc-preview__stat-label">TM leverage</span>
        </div>
        <div className="vc-preview__stat">
          <span className="vc-preview__stat-value">3</span>
          <span className="vc-preview__stat-label">QA flags</span>
        </div>
      </div>
      <div className="vc-preview__segments">
        {SEGMENTS.map((segment) => (
          <Segment key={segment.index} {...segment} />
        ))}
      </div>
      <div className="vc-preview__side">
        <div className="vc-side-panel">
          <div className="vc-side-panel__title">Translation memory</div>
          <div className="vc-side-panel__row">
            <span>Best match</span>
            <strong>100%</strong>
          </div>
          <div className="vc-side-panel__row">
            <span>Fuzzy 75–99</span>
            <strong>212</strong>
          </div>
          <div className="vc-side-panel__row">
            <span>New segments</span>
            <strong>486</strong>
          </div>
        </div>
        <div className="vc-side-panel">
          <div className="vc-side-panel__title">Terminology</div>
          <div className="vc-side-panel__row">
            <span>calibration</span>
            <strong>calibrage</strong>
          </div>
          <div className="vc-side-panel__row">
            <span>seal</span>
            <strong>joint</strong>
          </div>
          <div className="vc-side-panel__row">
            <span>torque</span>
            <strong>serrage</strong>
          </div>
        </div>
      </div>
    </div>
  </PreviewFrame>
);

/** Quality evaluation preview. */
export const QualityPreview: React.FC = () => (
  <PreviewFrame label="Quality evaluation · MQM profile v3 · de-DE" note="Synthetic scores for illustration.">
    <div className="vc-preview__body">
      <div className="vc-preview__toolbar">
        <div className="vc-preview__stat">
          <span className="vc-preview__stat-value">98.2</span>
          <span className="vc-preview__stat-label">Score / 100</span>
        </div>
        <div className="vc-preview__stat">
          <span className="vc-preview__stat-value">7</span>
          <span className="vc-preview__stat-label">Findings</span>
        </div>
        <div className="vc-preview__stat">
          <span className="vc-preview__stat-value">2</span>
          <span className="vc-preview__stat-label">Critical</span>
        </div>
        <div className="vc-preview__stat">
          <span className="vc-preview__stat-value">Pass</span>
          <span className="vc-preview__stat-label">Threshold</span>
        </div>
      </div>
      <div className="vc-preview__segments">
        <div className="vc-segment vc-segment--attention">
          <div className="vc-segment__index">S-118</div>
          <div>
            <div className="vc-segment__target">Terminology · major</div>
            <div className="vc-segment__source">
              &ldquo;Dichtung&rdquo; rendered as &ldquo;Dichtung&rdquo; (gasket) instead of the approved
              &ldquo;Dichtring&rdquo;.
            </div>
            <div className="vc-segment__footer">
              <span className="vc-chip vc-chip--attention">Major</span>
              <span className="vc-chip vc-chip--term">Termbase</span>
            </div>
          </div>
        </div>
        <div className="vc-segment vc-segment--attention">
          <div className="vc-segment__index">S-204</div>
          <div>
            <div className="vc-segment__target">Accuracy · critical</div>
            <div className="vc-segment__source">
              Measurement unit omitted from a safety instruction; meaning altered.
            </div>
            <div className="vc-segment__footer">
              <span className="vc-chip vc-chip--attention">Critical</span>
              <span className="vc-chip vc-chip--match">Adjudicated</span>
            </div>
          </div>
        </div>
        <div className="vc-segment vc-segment--confirmed">
          <div className="vc-segment__index">S-247</div>
          <div>
            <div className="vc-segment__target">Style · minor</div>
            <div className="vc-segment__source">Register inconsistent with the approved style guide.</div>
            <div className="vc-segment__footer">
              <span className="vc-chip vc-chip--confirmed">Resolved</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  </PreviewFrame>
);

/** Workflow / delivery preview. */
export const WorkflowPreview: React.FC = () => {
  const stages = [
    { name: "Preparation", state: "done" },
    { name: "Translation", state: "done" },
    { name: "Review", state: "active" },
    { name: "QA", state: "pending" },
    { name: "Delivery", state: "pending" },
  ];
  return (
    <PreviewFrame label="Project workflow · instance #214" note="Synthetic workflow state for illustration.">
      <div className="vc-preview__body">
        <div style={{ display: "flex", gap: 6, marginBottom: 16, flexWrap: "wrap" }}>
          {stages.map((stage) => (
            <div
              key={stage.name}
              style={{
                flex: "1 1 88px",
                minWidth: 88,
                borderRadius: 6,
                padding: "9px 10px",
                fontSize: 11.5,
                fontWeight: 650,
                border: "1px solid",
                borderColor:
                  stage.state === "done" ? "#b6e3cb" : stage.state === "active" ? "#b5e9f8" : "#d8e2ea",
                background:
                  stage.state === "done" ? "#e8f6ee" : stage.state === "active" ? "#e6f8fd" : "#f8fafc",
                color: stage.state === "pending" ? "#526b7f" : "#10293d",
              }}
            >
              {stage.name}
            </div>
          ))}
        </div>
        <div className="vc-preview__segments">
          <div className="vc-segment">
            <div className="vc-segment__index">13:40</div>
            <div>
              <div className="vc-segment__source">
                Review assigned to a reviewer · due in 6 hours · service-level window open
              </div>
            </div>
          </div>
          <div className="vc-segment vc-segment--confirmed">
            <div className="vc-segment__index">11:02</div>
            <div>
              <div className="vc-segment__source">
                Translation completed · 1,204 of 1,204 segments confirmed · 0 QA critical
              </div>
            </div>
          </div>
          <div className="vc-segment">
            <div className="vc-segment__index">09:15</div>
            <div>
              <div className="vc-segment__source">
                Package assembled · 4 files · evidence verified · delivery awaiting handover
              </div>
            </div>
          </div>
        </div>
      </div>
    </PreviewFrame>
  );
};

/** Integration preview: a signed webhook delivery. */
export const IntegrationPreview: React.FC = () => (
  <PreviewFrame label="Webhook delivery · document.approved" note="Synthetic payload for illustration.">
    <div className="vc-preview__body">
      <pre
        tabIndex={0}
        role="region"
        aria-label="Synthetic example webhook request payload"
        style={{
          margin: 0,
          fontSize: 11.5,
          lineHeight: 1.65,
          fontFamily: "var(--vc-font-mono)",
          color: "#1c3a52",
          background: "#f8fafc",
          border: "1px solid #d8e2ea",
          borderRadius: 5,
          padding: 14,
          overflowX: "auto",
        }}
      >
{`POST /hooks/vertias
X-Vertias-Event-Type: document.approved
X-Vertias-Event-Id: 6b1f…
X-Vertias-Signature: v1=<hmac-sha256>
X-Vertias-Delivery-Id: 2c9a…

{
  "schema_version": 1,
  "event_type": "document.approved",
  "organisation_id": "…",
  "data": { "document_id": "…", "project_id": "…" }
}`}
      </pre>
      <div style={{ marginTop: 12, display: "flex", gap: 8, flexWrap: "wrap" }}>
        <span className="vc-chip vc-chip--confirmed">Attempt 1 · delivered</span>
        <span className="vc-chip vc-chip--match">At-least-once</span>
      </div>
    </div>
  </PreviewFrame>
);
