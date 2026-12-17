import React from "react";
import { PublicLink } from "../PublicShell";
import type { CaptureRecord } from "../product/Evidence";

export const P41Arrow = ({ size = 15 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" className="p41-arrow">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

export const P41Button: React.FC<{
  to: string;
  children: React.ReactNode;
  onNavigate: (to: string) => void;
  variant?: "accent" | "navy" | "outline" | "ghost" | "light";
  arrow?: boolean;
  className?: string;
}> = ({ to, children, onNavigate, variant = "accent", arrow = true, className }) => (
  <PublicLink
    to={to}
    onNavigate={onNavigate}
    className={`p41-btn p41-btn--${variant}${className ? ` ${className}` : ""}`}
  >
    <span>{children}</span>
    {arrow ? <P41Arrow /> : null}
  </PublicLink>
);

export const P41Eyebrow: React.FC<{ children: React.ReactNode; index?: string; dark?: boolean }> = ({
  children,
  index,
  dark,
}) => (
  <p className={`p41-eyebrow${dark ? " p41-eyebrow--dark" : ""}`}>
    {index ? <span className="p41-eyebrow__index">{index}</span> : <span className="p41-eyebrow__dot" aria-hidden="true" />}
    <span>{children}</span>
  </p>
);

export const P41SectionHead: React.FC<{
  eyebrow?: string;
  index?: string;
  title: React.ReactNode;
  lede?: React.ReactNode;
  id?: string;
  dark?: boolean;
  align?: "left" | "center";
}> = ({ eyebrow, index, title, lede, id, dark, align = "left" }) => (
  <div className={`p41-section-head${dark ? " p41-section-head--dark" : ""}${align === "center" ? " p41-section-head--center" : ""}`}>
    {eyebrow ? <P41Eyebrow index={index} dark={dark}>{eyebrow}</P41Eyebrow> : null}
    <h2 className="p41-h2" id={id}>{title}</h2>
    {lede ? <div className="p41-lede">{lede}</div> : null}
  </div>
);

export interface P41Annotation {
  label: string;
  detail?: string;
  place?: "tl" | "tr" | "bl" | "br";
  tone?: "cyan" | "green" | "amber";
}

export const P41Capture: React.FC<{
  capture: CaptureRecord;
  note?: string;
  annotations?: P41Annotation[];
  crop?: "wide" | "hero" | "natural";
  className?: string;
  darkCaption?: boolean;
  loading?: "eager" | "lazy";
}> = ({ capture, note, annotations = [], crop = "wide", className, darkCaption, loading = "lazy" }) => (
  <figure data-surface="light" className={`vc-capture p41-capture${crop === "hero" ? " p41-capture--hero" : ""}${className ? ` ${className}` : ""}`}>
    <div className="p41-capture__frame">
      <div className="p41-capture__stage" data-crop={crop}>
        <picture>
          <source srcSet={capture.src.replace(/\.png$/, ".webp")} type="image/webp" />
          <img src={capture.src} alt={capture.alt} width={1440} height={900} loading={loading} decoding="async" />
        </picture>
        {annotations.map((annotation) => (
          <span
            key={`${annotation.label}-${annotation.place ?? "tl"}`}
            className={`p41-annotation p41-annotation--${annotation.place ?? "tl"} p41-annotation--${annotation.tone ?? "cyan"}`}
          >
            <strong>{annotation.label}</strong>
            {annotation.detail ? <span>{annotation.detail}</span> : null}
          </span>
        ))}
      </div>
    </div>
    <figcaption className={`p41-capture__caption${darkCaption ? " p41-capture__caption--dark" : ""}`}>
      <div className="p41-capture__caption-main">
        <span className="p41-capture__title">{capture.title}</span>
        <span className="p41-capture__meta">{capture.route} · {capture.role}</span>
      </div>
      {note ? <p>{note}</p> : null}
      <span className="p41-capture__provenance">Screenshot of the running application · fictional demonstration data</span>
    </figcaption>
  </figure>
);

export interface FaqItem {
  question: string;
  answer: React.ReactNode;
}

export const P41Faq: React.FC<{ items: FaqItem[]; title?: string }> = ({ items, title = "Questions before an evaluation" }) => {
  const [open, setOpen] = React.useState<number | null>(0);
  return (
    <div className="p41-faq">
      <div className="p41-faq__head">
        <span>FAQ</span>
        <h2 className="p41-h2">{title}</h2>
      </div>
      <div className="p41-faq__list">
        {items.map((item, index) => {
          const isOpen = open === index;
          const panelId = `p41-faq-panel-${index}`;
          return (
            <div className={`p41-faq__item${isOpen ? " is-open" : ""}`} key={item.question}>
              <button
                type="button"
                className="p41-faq__question"
                aria-expanded={isOpen}
                aria-controls={panelId}
                onClick={() => setOpen(isOpen ? null : index)}
              >
                <span>{item.question}</span>
                <span className="p41-faq__icon" aria-hidden="true">{isOpen ? "−" : "+"}</span>
              </button>
              <div className="p41-faq__answer" id={panelId} hidden={!isOpen}>
                {item.answer}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};

export const P41CtaBand: React.FC<{
  title: React.ReactNode;
  copy: string;
  primary: { label: string; to: string };
  secondary?: { label: string; to: string };
  onNavigate: (to: string) => void;
  tone?: "cyan" | "paper";
}> = ({ title, copy, primary, secondary, onNavigate, tone = "cyan" }) => (
  <section className={`p41-cta-band p41-cta-band--${tone}`}>
    <div className="p41-cta-band__inner">
      <div>
        <p className="p41-cta-band__kicker">Next step</p>
        <h2>{title}</h2>
        <p className="p41-cta-band__copy">{copy}</p>
      </div>
      <div className="p41-cta-band__actions">
        <P41Button to={primary.to} onNavigate={onNavigate} variant="navy">{primary.label}</P41Button>
        {secondary ? <P41Button to={secondary.to} onNavigate={onNavigate} variant="outline">{secondary.label}</P41Button> : null}
      </div>
    </div>
  </section>
);

export const P41MechanismRail: React.FC = () => (
  <section className="p41-mechanism" aria-label="Verifiable platform facts">
    <div className="p41-mechanism__grid">
      <div><span>Production</span><strong>24 formats</strong><p>Documents and software resources, reconstructed rather than flattened.</p></div>
      <div><span>Control</span><strong>5 report families</strong><p>Portfolio, project, quality, operational and client-delivery reporting.</p></div>
      <div><span>Access</span><strong>6 roles</strong><p>Scoped from platform administration to client handover.</p></div>
      <div><span>Evidence</span><strong>Conditional Ed25519</strong><p>A package can be verified when signing is configured.</p></div>
    </div>
  </section>
);
