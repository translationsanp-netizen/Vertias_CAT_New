import { render, cleanup } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DeliveryRecord, EvidenceDocument, QaFinding, RecordMark, ReviewStages, SYNTHETIC_NOTE } from "../public/Evidence";
import { setupMotion } from "../public/motion";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/**
 * Phase 36.2 — evidence components and motion primitives.
 *
 * The evidence components carry an accuracy obligation as much as a visual one: a synthetic figure must be labelled,
 * a severity must not be colour-only, and a decorative "record mark" must not announce itself as a certification.
 * The motion primitives carry a durability obligation: content must never depend on an animation to be readable.
 */

describe("Phase 36.2 evidence components", () => {
  it("labels every delivery record as synthetic", () => {
    const { container } = render(<DeliveryRecord />);
    expect(container.textContent).toContain(SYNTHETIC_NOTE);
  });

  it("renders the delivery record as an ordered list so the ordinal is programmatic", () => {
    const { container } = render(<DeliveryRecord />);
    expect(container.querySelectorAll("ol > li").length).toBe(4);
  });

  it("confines the record to a light surface so dark-hero text rules cannot reach it", () => {
    // The Phase 27 cascade keys light-on-dark text off `data-surface`. An evidence panel that paints its own white
    // background inside a navy hero must declare the boundary or it inherits pale text on white.
    const { container } = render(<DeliveryRecord />);
    expect(container.querySelector('[data-surface="light"]')).not.toBeNull();
  });

  it("states QA severity in text, not colour alone", () => {
    const { container } = render(
      <ul>
        <QaFinding finding={{ id: "S-118", severity: "critical", category: "Accuracy", detail: "Unit omitted.", status: "Open" }} />
      </ul>,
    );
    expect(container.textContent).toContain("critical");
    // The word is also exposed to assistive technology with its role, not just visually.
    expect(container.textContent).toContain("severity");
  });

  it("marks review stages as current for assistive technology", () => {
    const { container } = render(<ReviewStages current={1} />);
    expect(container.textContent).toContain("(current stage)");
    expect(container.querySelectorAll('[data-state="current"]').length).toBe(1);
  });

  it("highlights a document segment with <mark>, not a bare coloured span", () => {
    const { container } = render(
      <EvidenceDocument segments={[{ index: "041", text: "calibration step 12", highlight: true }]} />,
    );
    expect(container.querySelector("mark")).not.toBeNull();
  });

  it("describes the record mark as illustrative rather than as certification", () => {
    const { container } = render(<RecordMark />);
    const mark = container.querySelector('[role="img"]');
    expect(mark).not.toBeNull();
    const label = mark?.getAttribute("aria-label") ?? "";
    expect(label).toMatch(/illustrative/i);
    expect(label).not.toMatch(/certif|verified|accredit|notaris|notariz/i);
  });

  it("never emits a fabricated customer, statistic or certification claim", () => {
    // A blunt guard against the most damaging kind of drift in marketing components.
    const source = readFileSync("src/public/Evidence.tsx", "utf8");
    for (const banned of ["ISO 27001", "SOC 2", "GDPR", "certified by", "trusted by", "world's leading", "% of customers"]) {
      expect(source.toLowerCase(), banned).not.toContain(banned.toLowerCase());
    }
  });
});

describe("Phase 36.2 motion primitives", () => {
  it("does not attach an observer when the user prefers reduced motion", () => {
    const observe = vi.fn();
    vi.stubGlobal("IntersectionObserver", vi.fn(() => ({ observe, unobserve: vi.fn(), disconnect: vi.fn() })));
    const matchMedia = vi.fn(() => ({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
    vi.stubGlobal("matchMedia", matchMedia);

    document.body.innerHTML = '<div data-reveal>Visible</div>';
    const teardown = setupMotion(document);

    expect(observe).not.toHaveBeenCalled();
    expect(typeof teardown).toBe("function");
  });

  it("reports reduced motion as the default when matchMedia is unavailable", () => {
    // A non-browser environment must fail safe: no motion, content visible.
    vi.stubGlobal("matchMedia", undefined);
    expect(() => setupMotion(document)).not.toThrow();
  });

  it("never hides content in CSS: the entrance animates from a transform", () => {
    // The Phase 31-34 suites assert `no opacity: 0` in the stylesheets, and the motion layer must keep that
    // property. If the reveal is written as `opacity: 0` + a class that restores it, a failed observer or a
    // disabled script leaves the page blank.
    const css = readFileSync("src/public/motion.css", "utf8");
    // Strip the keyframes: `opacity: 0` inside a `from` block is correct — it is where an entrance starts.
    // What must never exist is a *rule* that leaves an element transparent until a class arrives.
    const withoutKeyframes = css.replace(/@keyframes[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}/g, "");
    expect(withoutKeyframes).not.toMatch(/opacity\s*:\s*0\s*[;}]/);
  });

  it("disables every layer under reduced motion", () => {
    const css = readFileSync("src/public/motion.css", "utf8");
    expect(css).toContain("prefers-reduced-motion: reduce");
    // Ambient movement is switched off on small screens as well.
    expect(css).toMatch(/max-width:\s*640px/);
  });

  it("marks an element revealed when it intersects, and unobserves it", () => {
    const observe = vi.fn();
    const unobserve = vi.fn();
    /*
     * `setupMotion` installs two observers — a lead observer that arms a target
     * before it is on screen, and a viewport observer that reveals it — so the
     * mock has to keep each callback rather than overwrite the previous one.
     * `callbacks[0]` is the arming pass, `callbacks[1]` the reveal pass.
     */
    type Cb = (entries: { isIntersecting: boolean; target: Element }[]) => void;
    const callbacks: Cb[] = [];
    vi.stubGlobal(
      "IntersectionObserver",
      vi.fn((cb: Cb) => {
        callbacks.push(cb);
        return { observe, unobserve, disconnect: vi.fn() };
      }),
    );
    vi.stubGlobal("matchMedia", vi.fn(() => ({ matches: false })));

    /*
     * Phase 36.3.1 — the arming contract.
     *
     * 36.2 animated `[data-reveal]:not(.vc-revealed)`, which meant every target
     * animated at load and the observer only removed the animation afterwards.
     * The fix keys the animation on `data-vc-armed`, and this case now pins the
     * two-step behaviour that makes the entrance fire on *approach*:
     *
     *   the lead observer arms a target before it is on screen,
     *   the viewport observer then marks it revealed and unobserves it.
     *
     * A target that is already above the fold at load is deliberately never
     * observed: it is being read, so it must not be queued for a rise.
     */
    vi.stubGlobal("innerHeight", 800);
    document.body.innerHTML =
      '<div data-reveal="" style="position:absolute;top:4000px"></div>' +
      '<div data-reveal="" style="position:absolute;top:4000px"></div>';
    setupMotion(document);
    // Two targets × two observers (arming + reveal).
    expect(observe).toHaveBeenCalledTimes(4);

    const [first] = Array.from(document.querySelectorAll("[data-reveal]"));

    // Nothing is armed at load: the element is visible in its final state.
    expect(first.hasAttribute("data-vc-armed")).toBe(false);

    expect(callbacks).toHaveLength(2);

    callbacks[0]([{ isIntersecting: true, target: first }]);
    expect(first.getAttribute("data-vc-armed")).toBe("");

    callbacks[1]([{ isIntersecting: true, target: first }]);
    expect(first.classList.contains("vc-revealed")).toBe(true);
    // One-shot: the entrance must not replay when the reader scrolls back up.
    expect(unobserve).toHaveBeenCalledWith(first);
  });

  it("adds no scroll listener", () => {
    const source = readFileSync("src/public/motion.ts", "utf8");
    expect(source).not.toMatch(/addEventListener\(\s*["']scroll/);
    expect(source).not.toMatch(/onscroll/);
  });
});
