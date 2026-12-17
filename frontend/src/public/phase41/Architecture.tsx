import React from "react";
import { PublicLink } from "../PublicShell";

const LAYERS = [
  {
    id: "production",
    index: "01",
    kicker: "Produce",
    title: "Production",
    copy: "Source files become structured segments. The editor keeps the document around the sentence, with memory, terminology and revision state in the same window.",
    links: [
      ["Translation production", "/platform/translation-production"],
      ["Translation memory", "/platform/translation-memory"],
      ["Terminology", "/platform/terminology"],
      ["File formats", "/platform/file-formats"],
    ],
    note: "Machine translation, where configured, sits inside this layer as a provider — not as a bundled engine or a peer capability.",
  },
  {
    id: "control",
    index: "02",
    kicker: "Control",
    title: "Quality & review",
    copy: "Review and quality are separate records. A reviewer records a decision; deterministic checks record findings against rules and segments. Both gate what may be delivered.",
    links: [
      ["Review and approval", "/platform/review"],
      ["Quality assurance", "/platform/quality"],
      ["Workflow and lifecycle", "/platform/workflow"],
    ],
  },
  {
    id: "evidence",
    index: "03",
    kicker: "Evidence",
    title: "Delivery & reporting",
    copy: "The operational record is readable as reporting and enforceable at delivery. Figures resolve to the segments they count; a package records the revision it contains.",
    links: [
      ["Reporting", "/platform/reporting"],
      ["Delivery integrity", "/platform/delivery"],
      ["Delivery verification", "/verify"],
    ],
  },
  {
    id: "assurance",
    index: "04",
    kicker: "Assurance",
    title: "Access & assurance",
    copy: "Roles, tenancy, API access and identity are boundaries around the same record. Controls are enforced below the interface; signing is conditional on a configured authority.",
    links: [
      ["Security and access", "/security"],
      ["API and developers", "/integrations"],
      ["Capability register", "/library"],
    ],
  },
];

export const Architecture: React.FC<{ onNavigate: (to: string) => void; dark?: boolean }> = ({ onNavigate, dark }) => (
  <div className={`p41-arch${dark ? " p41-arch--dark" : ""}`}>
    <div className="p41-arch__head">
      <span>One project record</span>
      <i aria-hidden="true" />
      <small>read by every layer</small>
    </div>
    <div className="p41-arch__layers">
      {LAYERS.map((layer) => (
        <article className="p41-arch__layer" key={layer.id} data-layer={layer.id}>
          <div className="p41-arch__marker" aria-hidden="true">{layer.index}</div>
          <div className="p41-arch__body">
            <div className="p41-arch__title">
              <span>{layer.kicker}</span>
              <h3>{layer.title}</h3>
            </div>
            <p>{layer.copy}</p>
            <div className="p41-arch__links">
              {layer.links.map(([label, to]) => (
                <PublicLink key={to} to={to} onNavigate={onNavigate}>{label} <span aria-hidden="true">↗</span></PublicLink>
              ))}
            </div>
            {layer.note ? <p className="p41-arch__note">{layer.note}</p> : null}
          </div>
        </article>
      ))}
    </div>
    <div className="p41-arch__foot">
      <span className="p41-arch__foot-dot" aria-hidden="true" />
      <span>Client handover and independent verification</span>
      <PublicLink to="/verify" onNavigate={onNavigate}>Read the process <span aria-hidden="true">→</span></PublicLink>
    </div>
  </div>
);
