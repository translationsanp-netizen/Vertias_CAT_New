import React, { useState } from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES } from "../product/Evidence";
import { P41Capture } from "./UI";

const CAPABILITIES = [
  { slug: "translation-production", name: "Translation production", summary: "The segment grid, document structure, revision state and memory in one workspace.", capture: "C05", evidence: "C05 · C06" },
  { slug: "review", name: "Review and approval", summary: "A queue with attributed, dated decisions that delivery depends on.", capture: "C09", evidence: "C09" },
  { slug: "quality", name: "Quality assurance", summary: "Deterministic findings, each naming its rule and its segment.", capture: "C10", evidence: "C10" },
  { slug: "translation-memory", name: "Translation memory", summary: "Organisation memories with explainable match scoring and concordance.", capture: "C05", evidence: "C05" },
  { slug: "terminology", name: "Terminology", summary: "Approved concepts with preferred, admitted and forbidden terms by language.", capture: "C08", evidence: "C08" },
  { slug: "delivery", name: "Delivery integrity", summary: "Hashed packages, conditional Ed25519 attestation and immutable delivery.", capture: "C17", evidence: "C17 · E01 · E02" },
  { slug: "reporting", name: "Reporting", summary: "Five report families computed by query, with metric definitions attached.", capture: "C12", evidence: "C12" },
  { slug: "workflow", name: "Workflow and lifecycle", summary: "Per-document state with validated transitions and business calendars.", capture: "C03", evidence: "C03" },
  { slug: "file-formats", name: "File formats", summary: "Twenty-four document and resource formats, with structure retained.", capture: "C03", evidence: "24-format register" },
];

export const CapabilityExplorer: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => {
  const [active, setActive] = useState(0);
  const item = CAPABILITIES[active];
  const capture = CAPTURES[item.capture];
  return (
    <div className="p41-explorer">
      <div className="p41-explorer__list" role="list" aria-label="Platform capabilities">
        {CAPABILITIES.map((cap, index) => (
          <button
            key={cap.slug}
            type="button"
            className={`p41-explorer__item${active === index ? " is-active" : ""}`}
            aria-pressed={active === index}
            onClick={() => setActive(index)}
          >
            <span className="p41-explorer__num">{String(index + 1).padStart(2, "0")}</span>
            <span className="p41-explorer__copy">
              <strong>{cap.name}</strong>
              <span>{cap.summary}</span>
            </span>
            <span className="p41-explorer__evidence">{cap.evidence}</span>
            <span className="p41-explorer__arrow" aria-hidden="true">→</span>
          </button>
        ))}
      </div>
      <div className="p41-explorer__panel">
        <div className="p41-explorer__panel-head">
          <span>{item.name}</span>
          <PublicLink to={`/platform/${item.slug}`} onNavigate={onNavigate}>Open capability <span aria-hidden="true">→</span></PublicLink>
        </div>
        <P41Capture capture={capture} note={item.summary} />
      </div>
    </div>
  );
};
