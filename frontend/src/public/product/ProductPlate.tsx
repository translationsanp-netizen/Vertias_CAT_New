import React from "react";
import type { CaptureRecord } from "./Evidence";

export type PlateAnnotation = {
  label: string;
  detail?: string;
  place: "tl" | "tr" | "bl" | "br";
  tone?: "cyan" | "green" | "amber";
};

interface ProductPlateProps {
  capture: CaptureRecord;
  /** A sentence explaining what the reader is looking at. */
  note?: string;
  /** Show a restrained application-window bar above the capture. */
  chrome?: boolean;
  /** The address-like label in the window bar. It is decorative, not a live URL. */
  chromeLabel?: string;
  /** Annotation chips placed over the capture. They describe visible content; they do not add it. */
  annotations?: PlateAnnotation[];
  /** Crop the image inside a fixed-height stage. */
  crop?: "none" | "hero" | "wide";
  className?: string;
}

/**
 * A real product capture presented as evidence.
 *
 * The frame around it is permitted decoration: a window bar, a hairline and a caption. The pixels
 * inside it are never composited, redrawn or invented. Annotations are labels pointing at what is
 * already on the screen, and the caption always states that the data is fictional.
 */
export const ProductPlate: React.FC<ProductPlateProps> = ({
  capture,
  note,
  chrome = true,
  chromeLabel,
  annotations = [],
  crop = "none",
  className,
}) => (
  <figure
    data-surface="light"
    className={[
      "vc-capture",
      "p40-plate",
      crop === "hero" ? "p40-plate--hero" : "",
      crop === "wide" ? "p40-plate--wide" : "",
      className ?? "",
    ]
      .filter(Boolean)
      .join(" ")}
  >
    <div className="p40-plate__window">
      {chrome ? (
        <div className="p40-plate__chrome" aria-hidden="true">
          <span className="p40-plate__dots">
            <i />
            <i />
            <i />
          </span>
          <span className="p40-plate__address">{chromeLabel ?? "app.veritascat.com / demonstration workspace"}</span>
          <span className="p40-plate__status">Demo</span>
        </div>
      ) : null}
      <div className={`p40-plate__stage p40-plate__stage--${crop}`}>
        <picture>
          <source srcSet={capture.src.replace(/\.png$/, ".webp")} type="image/webp" />
          <img
            src={capture.src}
            alt={capture.alt}
            width={1440}
            height={900}
            loading={crop === "hero" ? "eager" : "lazy"}
            decoding="async"
          />
        </picture>
        {annotations.map((annotation) => (
          <span
            key={`${annotation.label}-${annotation.place}`}
            className={`p40-annotation p40-annotation--${annotation.place} p40-annotation--${annotation.tone ?? "cyan"}`}
          >
            <strong>{annotation.label}</strong>
            {annotation.detail ? <span>{annotation.detail}</span> : null}
          </span>
        ))}
      </div>
    </div>
    <figcaption className="p40-plate__caption">
      <span className="p40-plate__title">{capture.title}</span>
      <span className="p40-plate__meta">
        {capture.route} · {capture.role}
      </span>
      {note ? <span className="p40-plate__note">{note}</span> : null}
      <span className="p40-plate__provenance">
        Screenshot of the running application · fictional demonstration data
      </span>
    </figcaption>
  </figure>
);
