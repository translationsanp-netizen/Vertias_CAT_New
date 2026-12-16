import React from "react";
import { PublicLink } from "../PublicShell";

interface Layer {
  id: string;
  index: string;
  title: string;
  copy: string;
  links: Array<{ label: string; to: string }>;
  note?: string;
}

const LAYERS: Layer[] = [
  {
    id: "production",
    index: "01",
    title: "Production",
    copy:
      "Source files become structured segments. Translators work with memory, terminology and revision state in the same window as the document.",
    links: [
      { label: "Translation production", to: "/platform/translation-production" },
      { label: "Translation memory", to: "/platform/translation-memory" },
      { label: "Terminology", to: "/platform/terminology" },
    ],
    note: "Machine translation, where an organisation configures a provider, sits inside this layer. It is not a bundled engine.",
  },
  {
    id: "control",
    index: "02",
    title: "Control",
    copy:
      "Review and quality are separate records. A reviewer records a decision; deterministic checks record findings against rules and segments. Both gate what can be delivered.",
    links: [
      { label: "Review and approval", to: "/platform/review" },
      { label: "Quality assurance", to: "/platform/quality" },
      { label: "Workflow and lifecycle", to: "/platform/workflow" },
    ],
  },
  {
    id: "evidence",
    index: "03",
    title: "Evidence",
    copy:
      "The operational record is readable as reporting and enforceable at delivery. Figures resolve to the segments they count; a package records exactly which revision it contains.",
    links: [
      { label: "Reporting", to: "/platform/reporting" },
      { label: "Delivery integrity", to: "/platform/delivery" },
    ],
  },
  {
    id: "assurance",
    index: "04",
    title: "Assurance",
    copy:
      "Access, signatures and integration are boundaries around the same record. Roles and tenant scope are enforced below the interface; signatures are conditional on a configured authority.",
    links: [
      { label: "Security and access", to: "/security" },
      { label: "Delivery verification", to: "/verify" },
      { label: "Integrations and API", to: "/integrations" },
    ],
  },
];

export const ArchitectureMap: React.FC<{
  compact?: boolean;
  className?: string;
  onNavigate: (to: string) => void;
}> = ({ compact = false, className, onNavigate }) => (
  <div className={`p40-arch${compact ? " p40-arch--compact" : ""}${className ? ` ${className}` : ""}`}>
    <div className="p40-arch__head">
      <span className="p40-arch__head-label">One project record</span>
      <span className="p40-arch__head-line" aria-hidden="true" />
      <span className="p40-arch__head-note">read by every layer</span>
    </div>
    <ol className="p40-arch__layers">
      {LAYERS.map((layer) => (
        <li className="p40-arch__layer" key={layer.id}>
          <div className="p40-arch__marker" aria-hidden="true">
            <span>{layer.index}</span>
          </div>
          <div className="p40-arch__body">
            <div className="p40-arch__title-row">
              <h3>{layer.title}</h3>
              <span className="p40-arch__layer-id">Layer {layer.index}</span>
            </div>
            <p className="p40-arch__copy">{layer.copy}</p>
            <div className="p40-arch__links">
              {layer.links.map((link) => (
                <PublicLink key={link.to} to={link.to} onNavigate={onNavigate} className="p40-arch__link">
                  {link.label} <span aria-hidden="true">↗</span>
                </PublicLink>
              ))}
            </div>
            {layer.note && !compact ? <p className="p40-arch__note">{layer.note}</p> : null}
          </div>
        </li>
      ))}
    </ol>
    <div className="p40-arch__foot">
      <span className="p40-arch__foot-mark" aria-hidden="true" />
      <span>Client handover and independent verification</span>
      <PublicLink to="/verify" onNavigate={onNavigate} className="p40-arch__foot-link">
        Read the verification process <span aria-hidden="true">→</span>
      </PublicLink>
    </div>
  </div>
);
