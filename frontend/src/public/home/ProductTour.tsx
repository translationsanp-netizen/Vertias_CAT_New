import React, { useRef, useState } from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES } from "../product/Evidence";
import { ProductPlate } from "../product/ProductPlate";

interface TourStep {
  id: string;
  index: string;
  label: string;
  short: string;
  capture: string;
  headline: string;
  body: string;
  link: { label: string; to: string };
  annotations: Array<{ label: string; detail?: string; place: "tl" | "tr" | "bl" | "br"; tone?: "cyan" | "green" | "amber" }>;
}

const STEPS: TourStep[] = [
  {
    id: "control",
    index: "01",
    label: "Project control",
    short: "Portfolio state, assignments, delivery readiness.",
    capture: "C01",
    headline: "The project state is computed, not collected.",
    body:
      "Active projects, segment progress, open quality findings and overdue work are one operational view. Each figure resolves to the records beneath it.",
    link: { label: "Platform overview", to: "/platform" },
    annotations: [
      { label: "Computed", detail: "portfolio metrics", place: "bl" },
      { label: "Assignment-scoped", detail: "role visibility", place: "tr" },
    ],
  },
  {
    id: "translate",
    index: "02",
    label: "Translate",
    short: "Segment grid, memory leverage, approved terms.",
    capture: "C05",
    headline: "The editor keeps the document around the sentence.",
    body:
      "Source and target sit together with the document structure intact. A 101% context match is offered, not applied; approved terminology is visible beside the work; the segment carries its revision and review state.",
    link: { label: "Translation production", to: "/platform/translation-production" },
    annotations: [
      { label: "101%", detail: "context match", place: "tr", tone: "cyan" },
      { label: "r2 · REV", detail: "reviewed revision", place: "br", tone: "green" },
    ],
  },
  {
    id: "review",
    index: "03",
    label: "Review",
    short: "A queue, a decision, an attributable record.",
    capture: "C09",
    headline: "Review is a gate that delivery can depend on.",
    body:
      "The reviewer sees progress, open findings and pending changes before opening a document. The decision is recorded against the revision with the reviewer and their written basis.",
    link: { label: "Review and approval", to: "/platform/review" },
    annotations: [
      { label: "Recorded decision", detail: "named reviewer", place: "bl", tone: "green" },
      { label: "Delivery gate", detail: "approval required", place: "tr" },
    ],
  },
  {
    id: "quality",
    index: "04",
    label: "Quality",
    short: "Deterministic findings, located to a segment.",
    capture: "C10",
    headline: "The platform finds fault with its own output.",
    body:
      "A non-approved term, a numeric mismatch, a whitespace defect and an expansion warning — each names its rule, its severity and the segment it applies to. A clean run is not the same claim as a good translation.",
    link: { label: "Quality assurance", to: "/platform/quality" },
    annotations: [
      { label: "term.missing_preferred", detail: "Lieferant → Auftragnehmer", place: "bl", tone: "amber" },
      { label: "0 blocking", detail: "4 advisory", place: "tr" },
    ],
  },
  {
    id: "deliver",
    index: "05",
    label: "Deliver",
    short: "Hashes, attestation, immutable handover.",
    capture: "C17",
    headline: "The recipient can check the package without trusting the sender.",
    body:
      "Per-file SHA-256 digests and a manifest fingerprint are on the record. Where signing is configured, an Ed25519 attestation binds them to a named key. Signing is conditional — and the delivery says so when it is absent.",
    link: { label: "Delivery integrity", to: "/platform/delivery" },
    annotations: [
      { label: "Signed & verified", detail: "Ed25519 · demo-key-1", place: "tr", tone: "green" },
      { label: "Manifest SHA-256", detail: "on the record", place: "bl" },
    ],
  },
];

export const ProductTour: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => {
  const [active, setActive] = useState(1);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const activate = (index: number) => {
    const step = STEPS[index];
    if (!step) return;
    setActive(index);
    tabRefs.current[index]?.focus();
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const last = STEPS.length - 1;
    if (event.key === "ArrowDown" || event.key === "ArrowRight") {
      event.preventDefault();
      activate(active === last ? 0 : active + 1);
    } else if (event.key === "ArrowUp" || event.key === "ArrowLeft") {
      event.preventDefault();
      activate(active === 0 ? last : active - 1);
    } else if (event.key === "Home") {
      event.preventDefault();
      activate(0);
    } else if (event.key === "End") {
      event.preventDefault();
      activate(last);
    }
  };

  const step = STEPS[active];
  const capture = CAPTURES[step.capture];

  return (
    <div className="p40-tour">
      <div
        role="tablist"
        aria-label="Product demonstration chapters"
        aria-orientation="vertical"
        className="p40-tour__tabs"
        onKeyDown={onKeyDown}
      >
        {STEPS.map((item, index) => (
          <button
            key={item.id}
            ref={(node) => {
              tabRefs.current[index] = node;
            }}
            type="button"
            role="tab"
            id={`tour-tab-${item.id}`}
            aria-selected={active === index}
            aria-controls={`tour-panel-${item.id}`}
            tabIndex={active === index ? 0 : -1}
            className={`p40-tour__tab${active === index ? " is-active" : ""}`}
            onClick={() => setActive(index)}
          >
            <span className="p40-tour__tab-index">{item.index}</span>
            <span className="p40-tour__tab-copy">
              <strong>{item.label}</strong>
              <span>{item.short}</span>
            </span>
            <span className="p40-tour__tab-arrow" aria-hidden="true">→</span>
          </button>
        ))}
        <div className="p40-tour__tabs-note">
          <span className="p40-tour__live-dot" aria-hidden="true" />
          Screens are from a seeded demonstration workspace. Use the tabs or arrow keys.
        </div>
      </div>

      <div
        className="p40-tour__panel"
        role="tabpanel"
        id={`tour-panel-${step.id}`}
        aria-labelledby={`tour-tab-${step.id}`}
        tabIndex={0}
      >
        <div className="p40-tour__panel-head">
          <p className="p40-tour__kicker">
            <span>{step.index}</span> / {step.label}
          </p>
          <h3>{step.headline}</h3>
          <p>{step.body}</p>
        </div>
        <ProductPlate
          capture={capture}
          chrome
          chromeLabel={`app.veritascat.com · ${step.label.toLowerCase()} · demonstration workspace`}
          annotations={step.annotations}
          crop="wide"
          className="p40-tour__plate"
        />
        <div className="p40-tour__panel-foot">
          <span>Recorded from the running application · synthetic Meridian tenant</span>
          <PublicLink to={step.link.to} onNavigate={onNavigate} className="p40-tour__link">
            {step.link.label} <span aria-hidden="true">→</span>
          </PublicLink>
        </div>
      </div>
    </div>
  );
};
