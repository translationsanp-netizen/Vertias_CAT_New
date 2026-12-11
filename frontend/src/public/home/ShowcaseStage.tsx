import React from "react";
import { WorkspaceView, DOCK_MODES, type DockMode } from "./WorkspaceView";

/**
 * The one product surface on the homepage.
 *
 * Phase 36.5 reduced the page to a single interface, shown large. The 36.4 page
 * had four: a hero workbench, a workspace, a capabilities panel and a quality
 * record. Repeating a dashboard in every section is what made the page read as a
 * product tour rather than an argument, so the interface appears once, at the
 * largest scale on the page, and the rest of the page is carried by artwork and
 * typography.
 *
 * Two variants:
 *
 *   "hero"  a single viewport of the workspace, cropped by the hero's own frame.
 *           No controls — the hero's job is the claim, and a control strip under a
 *           headline competes with it.
 *   "full"  the full workspace with the dock's four panels switchable, because a
 *           reader who has scrolled this far is asking what the product does.
 *
 * The panel switcher is a real tablist: `aria-selected`, roving arrow keys, Home
 * and End. The panels themselves are illustrations (`role="img"` with an accessible
 * name), because they are pictures of interface and contain nothing operable.
 */

type Variant = "hero" | "full";

export const ShowcaseStage: React.FC<{ variant?: Variant }> = ({ variant = "full" }) => {
  const [mode, setMode] = React.useState<DockMode>("matches");
  const tabRefs = React.useRef<Record<string, HTMLButtonElement | null>>({});

  const onKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>, index: number) => {
    const last = DOCK_MODES.length - 1;
    let next = index;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") next = index === last ? 0 : index + 1;
    else if (event.key === "ArrowLeft" || event.key === "ArrowUp") next = index === 0 ? last : index - 1;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = last;
    else return;
    event.preventDefault();
    const target = DOCK_MODES[next];
    setMode(target.id);
    tabRefs.current[target.id]?.focus();
  };

  if (variant === "hero") {
    return (
      <figure className="hp2-stage hp2-stage--hero">
        <div className="hp2-stage__frame">
          <WorkspaceView rows={3} mode="matches" />
        </div>
        <figcaption className="hp2-stage__caption">
          <span className="hp2-stage__tag">Illustrative</span>
          <span className="vc-synthetic-note">Synthetic project data, not a customer file.</span>
        </figcaption>
      </figure>
    );
  }

  return (
    <figure className="hp2-stage hp2-stage--full">
      <div className="hp2-stage__bar">
        <div className="hp2-stage__tabs" role="tablist" aria-label="Workspace panels">
          {DOCK_MODES.map((item, index) => (
            <button
              key={item.id}
              ref={(node) => {
                tabRefs.current[item.id] = node;
              }}
              type="button"
              role="tab"
              id={`hp2-tab-${item.id}`}
              aria-selected={mode === item.id}
              aria-controls={`hp2-panel-${item.id}`}
              tabIndex={mode === item.id ? 0 : -1}
              className={`hp2-stage__tab${mode === item.id ? " is-active" : ""}`}
              onClick={() => setMode(item.id)}
              onKeyDown={(event) => onKeyDown(event, index)}
            >
              <span className="hp2-stage__tab-icon" aria-hidden="true">{item.icon}</span>
              {item.label}
            </button>
          ))}
        </div>
        <span className="hp2-stage__tag">Illustrative</span>
      </div>

      <div
        className="hp2-stage__frame"
        role="tabpanel"
        id={`hp2-panel-${mode}`}
        aria-labelledby={`hp2-tab-${mode}`}
        tabIndex={-1}
      >
        <WorkspaceView rows={7} mode={mode} />
      </div>

      <figcaption className="hp2-stage__caption">
        <span className="hp2-stage__tag">Illustrative</span>
        <span className="vc-synthetic-note">
          The shipped workspace, reconstructed from its own components. Synthetic content, corresponding
          to no customer, project or benchmark.
        </span>
      </figcaption>
    </figure>
  );
};
