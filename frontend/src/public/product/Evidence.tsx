import React from "react";

/**
 * Phase 39 — the product-evidence components.
 *
 * Every image on the VeritasCAT site is a screenshot of the running application, and every one is
 * captioned with what it is, where it came from and what it does not prove. That is the whole design
 * argument: a reader should be able to check a claim rather than take one.
 *
 * The captures live in `public/product/` and are copied from `docs/phase38/captures/`, which is the
 * single source of truth. `captureIndex` below repeats the identifying metadata so a caption cannot
 * drift from the artifact it describes.
 */

export interface CaptureRecord {
  id: string;
  src: string;
  alt: string;
  title: string;
  route: string;
  role: string;
  /** What the screen shows, in one sentence. */
  capability: string;
}

/**
 * The captures used on the public site.
 *
 * Deliberately short. C11, C14 and C15 are absent because they are empty states; publishing them
 * would be the exact failure the capability register exists to prevent. Their absence is not an
 * oversight and should not be "fixed" by adding them back without new data.
 */
export const CAPTURES: Record<string, CaptureRecord> = {
  C01: {
    id: "C01",
    src: "/product/c01-operations-dashboard.png",
    alt: "VeritasCAT operations dashboard showing thirteen computed metrics across two active translation projects, with portfolio completion, open quality findings and assignment load.",
    title: "Operations dashboard",
    route: "/dashboard",
    role: "Project manager",
    capability:
      "Cross-project operational state: completion, open quality findings, assignment load and delivery readiness, computed from live records rather than entered by hand.",
  },
  C03: {
    id: "C03",
    src: "/product/c03-project-workflow-states.png",
    alt: "Project workspace listing three documents at different workflow stages, each with its source SHA-256, quality gate state and coverage.",
    title: "Project workflow states",
    route: "/projects/{projectId}",
    role: "Project manager",
    capability:
      "Per-document lifecycle state, with the source document's SHA-256 recorded so the delivered translation can be traced to the exact file it was produced from.",
  },
  C05: {
    id: "C05",
    src: "/product/c05-translation-workspace.png",
    alt: "The VeritasCAT CAT editor: a two-column segment grid pairing English source sentences with their German translations, a 101 percent context match offered from translation memory, and a terminology panel. Segments carry a second-revision review badge.",
    title: "Translation workspace",
    route: "/projects/{projectId}/documents/{documentId}/editor",
    role: "Project manager and translator",
    capability:
      "Segment-level translation with translation-memory leverage, terminology, per-segment revision history and review state, in a document that keeps its structure.",
  },
  C06: {
    id: "C06",
    src: "/product/c06-translator-work-queue.png",
    alt: "A translator's My Work queue showing only the documents assigned to that translator, with word counts, review state and due dates.",
    title: "Translator work queue",
    route: "/my-work",
    role: "Translator",
    capability:
      "Work is scoped by assignment: a translator sees their own queue, not the organisation's.",
  },
  C08: {
    id: "C08",
    src: "/product/c08-terminology.png",
    alt: "Terminology management showing approved concepts with preferred and admitted terms per language, and a flagged forbidden variant.",
    title: "Terminology",
    route: "/resources/termbases",
    role: "Project manager",
    capability:
      "Approved terminology with per-language preferred, admitted and forbidden status, which is what quality checking is measured against.",
  },
  C09: {
    id: "C09",
    src: "/product/c09-review-queue.png",
    alt: "The reviewer workspace showing documents awaiting review with their progress, pending tracked changes, quality warnings and the latest recorded decision, including an approval by a named reviewer with a written rationale.",
    title: "Review and approval",
    route: "/reviews",
    role: "Reviewer",
    capability:
      "A review queue with recorded decisions: who approved which document, when, and on what basis. Review is a gate that delivery depends on, not a comment thread.",
  },
  C10: {
    id: "C10",
    src: "/product/c10-quality-assurance.png",
    alt: "Quality assurance findings listing a terminology violation where the German used a non-approved term, a number mismatch between source and target, a trailing whitespace mismatch and a length-expansion warning, each with severity and segment location.",
    title: "Quality assurance",
    route: "/qa",
    role: "Project manager",
    capability:
      "Findings computed from the translated content against the approved termbase and the source: a non-approved term, a numeric mismatch, a whitespace defect and an expansion warning, each located to a segment.",
  },
  C12: {
    id: "C12",
    src: "/product/c12-reports-catalogue.png",
    alt: "The reporting workspace with a defined period and scope, five report families, and a rendered executive portfolio report showing completion against a stated word total.",
    title: "Reporting",
    route: "/reports",
    role: "Project manager",
    capability:
      "Reports defined against a period and a scope, computed by query rather than assembled by hand, with the metric definitions shown alongside the figures.",
  },
  C17: {
    id: "C17",
    src: "/product/c17-delivery-attestation.png",
    alt: "The client handover portal showing an acknowledged delivery whose signed attestation reads Signed and verified, using Ed25519 with a named key identifier, schema version and manifest fingerprint.",
    title: "Signed delivery attestation",
    route: "/handover",
    role: "Project manager and client",
    capability:
      "A delivery whose contents are bound to a signature the recipient can verify independently, with the signing key identifier, schema version and manifest fingerprint on the record.",
  },
};

/** The two evidence states added in Phase 39 Stage 1. */
export const EVIDENCE: Record<string, CaptureRecord> = {
  E01: {
    id: "E01",
    src: "/product/e01-no-signing-authority.png",
    alt: "A delivery in a workspace with no signing authority configured. The attestation block reads Signature unavailable and explains that the workspace has no delivery signing authority, so this delivery is unsigned and should be verified through another channel.",
    title: "No signing authority configured",
    route: "/handover",
    role: "Project manager",
    capability:
      "When an installation has no signing authority, it does not pretend otherwise: the delivery is marked unsigned and the recipient is told to verify it through another channel.",
  },
  E02: {
    id: "E02",
    src: "/product/e02-immutability-refusal.png",
    alt: "The CAT editor on an acknowledged document. An edit attempt has been refused with a revision conflict naming the document, its version, its acknowledged state, and the instruction to reopen the document for controlled revision.",
    title: "An edit refused",
    route: "/projects/{projectId}/documents/{documentId}/editor",
    role: "Project manager",
    capability:
      "An acknowledged document refuses silent edits. The refusal names the document, its state and the only supported way forward: reopening it for a controlled, recorded revision.",
  },
};

export type CaptureSize = "hero" | "full" | "detail";

interface CaptureBlockProps {
  capture: CaptureRecord;
  size?: CaptureSize;
  /** Extra sentence under the caption, for a limitation or a qualification. */
  note?: string;
  className?: string;
}

/**
 * A screenshot presented as evidence: the image, then what it is.
 *
 * The caption is real text rather than baked into the image, so it is selectable, translatable,
 * readable by assistive technology and legible at every zoom level.
 */
export const CaptureBlock: React.FC<CaptureBlockProps> = ({
  capture,
  size = "full",
  note,
  className,
}) => (
  <figure data-surface="light" className={`vc-capture vc-capture--${size}${className ? ` ${className}` : ""}`}>
    <div className="vc-capture__frame">
      <picture>
        <source srcSet={capture.src.replace(/\.png$/, ".webp")} type="image/webp" />
        <img
          src={capture.src}
          alt={capture.alt}
          width={1440}
          height={900}
          loading={size === "hero" ? "eager" : "lazy"}
          decoding="async"
        />
      </picture>
    </div>
    <figcaption className="vc-capture__caption">
      <div className="vc-capture__head">
        <span className="vc-capture__title">{capture.title}</span>
        <span className="vc-capture__meta">
          {capture.route} · {capture.role}
        </span>
      </div>
      <p className="vc-capture__body">{capture.capability}</p>
      {note ? <p className="vc-capture__note">{note}</p> : null}
      <p className="vc-capture__provenance">
        Screenshot of the running application · fictional demonstration data
      </p>
    </figcaption>
  </figure>
);

/**
 * A long, full-width capture — used where the screen itself is the argument.
 */
export const HeroCapture: React.FC<{ capture: CaptureRecord; note?: string }> = ({
  capture,
  note,
}) => <CaptureBlock capture={capture} size="hero" note={note} />;

interface RecordBlockProps {
  src: string;
  poster: string;
  title: string;
  route: string;
  role: string;
  capability: string;
  note?: string;
}

/**
 * A silent screen recording.
 *
 * Muted, looped, and pausable. Reduced-motion visitors get the poster frame and nothing else: an
 * autoplaying video is a vestibular and a bandwidth cost that a preference can opt out of, so it
 * does.
 */
export const RecordBlock: React.FC<RecordBlockProps> = ({
  src,
  poster,
  title,
  route,
  role,
  capability,
  note,
}) => {
  const videoRef = React.useRef<HTMLVideoElement | null>(null);
  const [playing, setPlaying] = React.useState(false);

  React.useEffect(() => {
    const el = videoRef.current;
    if (!el) return;
    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      el.pause();
      setPlaying(false);
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            void el.play().then(() => setPlaying(true)).catch(() => setPlaying(false));
          } else {
            el.pause();
            setPlaying(false);
          }
        }
      },
      { threshold: 0.35 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);

  const toggle = () => {
    const el = videoRef.current;
    if (!el) return;
    if (el.paused) {
      void el.play().then(() => setPlaying(true)).catch(() => setPlaying(false));
    } else {
      el.pause();
      setPlaying(false);
    }
  };

  return (
    <figure className="vc-record">
      <div className="vc-record__frame">
        <video
          ref={videoRef}
          src={src}
          poster={poster}
          muted
          loop
          playsInline
          preload="metadata"
          aria-label={`Screen recording: ${title}`}
        />
        <button
          type="button"
          className="vc-record__toggle"
          onClick={toggle}
          aria-pressed={playing}
        >
          {playing ? "Pause" : "Play"}
        </button>
      </div>
      <figcaption className="vc-capture__caption">
        <div className="vc-capture__head">
          <span className="vc-capture__title">{title}</span>
          <span className="vc-capture__meta">
            {route} · {role}
          </span>
        </div>
        <p className="vc-capture__body">{capability}</p>
        {note ? <p className="vc-capture__note">{note}</p> : null}
        <p className="vc-capture__provenance">
          Screen recording of the running application · silent · fictional demonstration data
        </p>
      </figcaption>
    </figure>
  );
};

interface LimitationBlockProps {
  title?: string;
  items: React.ReactNode[];
}

/**
 * What a page does not claim.
 *
 * Mandatory on every capability page. It is styled as a quiet ruled block rather than a warning box:
 * stating a limitation is not an error state, it is the reason the rest of the page can be trusted.
 */
export const LimitationBlock: React.FC<LimitationBlockProps> = ({
  title = "What this page does not claim",
  items,
}) => (
  <aside className="vc-limits" aria-labelledby="vc-limits-title">
    <h2 className="vc-limits__title" id="vc-limits-title">
      {title}
    </h2>
    <ul className="vc-limits__list">
      {items.map((item, i) => (
        <li key={i}>{item}</li>
      ))}
    </ul>
  </aside>
);

interface CapabilityRowProps {
  capability: string;
  meaning: string;
  evidence?: string;
}

/**
 * One capability, stated plainly, with the capture that shows it.
 */
export const CapabilityRow: React.FC<CapabilityRowProps> = ({
  capability,
  meaning,
  evidence,
}) => (
  <div className="vc-cap-row">
    <h3 className="vc-cap-row__name">{capability}</h3>
    <p className="vc-cap-row__meaning">{meaning}</p>
    {evidence ? <span className="vc-cap-row__evidence">{evidence}</span> : null}
  </div>
);
