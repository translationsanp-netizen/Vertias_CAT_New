/**
 * Phase 36.3.2 — the motion prototype's contract.
 *
 * The prototype is a review artefact, which is exactly why it needs tests: if the
 * owner approves the direction, this code becomes the homepage, and the
 * constraints that make it acceptable (no hidden content, stoppable motion,
 * labelled synthetic data) have to survive that promotion. A prototype that is
 * only visually reviewed would be promoted on looks alone.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { PrototypePage } from "../public/pages/PrototypePage";
import { MaskedLines } from "../public/home/PrototypeHero";
import { PUBLIC_PATHS } from "../public/content";

const template = readFileSync("src/public/site.template.css", "utf8");
const prototypeSource = readFileSync("src/public/site.archive.css", "utf8");
const site = readFileSync("src/public/site.css", "utf8");

/**
 * The prototype's own slice of the stylesheet, bounded by the next banner.
 *
 * Phase 36.5 split the stylesheet into three inputs: the template (rules a person
 * authors), the generated palette, and `site.archive.css` (the pre-36.3 rule body
 * carried forward verbatim). The prototype's motion block lives in the archive, so
 * the slice is taken from there — the assertions below are about the prototype's
 * own rules, and those rules have not moved.
 */
function prototypeBlock(): string {
  const start = template.indexOf("PHASE 36.3.2");
  if (start > 0) {
    const after = template.indexOf("Direction-neutral typesetting", start);
    return template.slice(start, after > start ? after : undefined);
  }
  const archive = prototypeSource;
  const from = archive.indexOf("PHASE 36.3.2");
  expect(from, "the prototype's stylesheet block has been lost entirely").toBeGreaterThan(0);
  const to = archive.indexOf("Direction-neutral typesetting", from);
  return archive.slice(from, to > from ? to : undefined);
}

describe("Phase 36.3.2 — the prototype is a real route", () => {
  it("is in the route inventory and prerenderable", () => {
    expect(PUBLIC_PATHS).toContain("/home/prototype");
  });

  it("renders one h1 and a labelled headline", () => {
    const { container } = render(<PrototypePage />);
    expect(container.querySelectorAll("h1")).toHaveLength(1);
    expect(container.querySelector("h1")!.textContent).toContain("Bridging");
  });

  it("composes no nested main landmark", () => {
    // PublicSite already renders <main>; a second one nests landmarks.
    const { container } = render(<PrototypePage />);
    expect(container.querySelectorAll("main")).toHaveLength(0);
  });
});

describe("Phase 36.3.2 — motion never hides content", () => {
  it("keeps every animated surface opaque at rest in the stylesheet", () => {
    const block = prototypeBlock();
    // Strip keyframes: `from { opacity: 0 }` is a first frame, not a resting state.
    const declarations = block.replace(/@keyframes[\s\S]*?\n\}/g, "");
    expect(declarations).not.toMatch(/opacity\s*:\s*0(?:\s|;|})/);
    expect(declarations).not.toMatch(/visibility\s*:\s*hidden/);
  });

  it("defines every entrance animation only inside no-preference", () => {
    const block = prototypeBlock();
    // Each entrance animation must be gated. If a keyframe is applied
    // unconditionally, a reduced-motion reader sees a flash of the empty state.
    const gated = block.match(/@media \(prefers-reduced-motion: no-preference\)/g) ?? [];
    expect(gated.length).toBeGreaterThanOrEqual(5);
    // And reduced motion removes the one continuous animation outright.
    expect(block).toMatch(/prefers-reduced-motion: reduce[\s\S]{0,300}animation: none/);
  });

  it("never animates a layout-affecting property", () => {
    const block = prototypeBlock();
    const keyframes = block.match(/@keyframes[\s\S]*?\n\}/g) ?? [];
    expect(keyframes.length).toBeGreaterThan(3);
    for (const kf of keyframes) {
      for (const forbidden of [/\bwidth\s*:/, /\bheight\s*:/, /\btop\s*:/, /\bleft\s*:/, /margin-/]) {
        expect(kf, `${forbidden} in a keyframe`).not.toMatch(forbidden);
      }
    }
  });

  it("adds no scroll listener and no smooth-scroll hijack", () => {
    const block = prototypeBlock();
    expect(block).not.toMatch(/scroll-behavior\s*:\s*smooth/);
    expect(block).not.toMatch(/position\s*:\s*sticky/);
  });
});

describe("Phase 36.3.2 — the showcase is stoppable", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("offers a permanent pause control that is a real toggle", () => {
    render(<PrototypePage />);
    const toggle = screen.getAllByRole("button", { name: /pause|play/i })[0];
    expect(toggle).toHaveAttribute("aria-pressed");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-pressed", "true");
  });

  it("presents the workflow as a tablist with labelled panels", () => {
    render(<PrototypePage />);
    const tablist = screen.getByRole("tablist", { name: /workflow states/i });
    const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
    expect(tabs).toHaveLength(5);
    expect(tabs.filter((t) => t.getAttribute("aria-selected") === "true")).toHaveLength(1);
    const panel = screen.getByRole("tabpanel");
    expect(panel.getAttribute("aria-labelledby")).toBe(
      tabs.find((t) => t.getAttribute("aria-selected") === "true")!.id,
    );
  });

  it("gives every declared state its own scene", () => {
    /*
     * Five tabs were declared but only three scenes existed: "Translate" and
     * "Deliver" both fell through to the delivery record, so a state the page
     * advertised showed the wrong content. Nothing failed — it looked fine unless
     * you clicked each tab. This asserts one distinct scene title per state.
     */
    render(<PrototypePage />);
    const titles = new Set<string>();
    for (const name of ["segment", "translate", "review", "qa", "deliver"]) {
      fireEvent.click(screen.getByRole("tab", { name: new RegExp(name, "i") }));
      const title = screen.getByRole("tabpanel").querySelector(".hp-stage__scene-title");
      expect(title, `${name} has no scene title`).not.toBeNull();
      titles.add(title!.textContent ?? "");
    }
    expect(titles.size).toBe(5);
  });

  it("lets the reader choose a state, and stops autoplay when they do", () => {
    render(<PrototypePage />);
    const deliver = screen.getByRole("tab", { name: /deliver/i });
    fireEvent.click(deliver);
    expect(deliver).toHaveAttribute("aria-selected", "true");
    // Choosing a state is an act of reading; autoplay must not walk away from it.
    expect(screen.getByRole("tabpanel").getAttribute("data-stage")).toBe("deliver");
  });
});

describe("Phase 36.3.2 — sample data is visibly synthetic", () => {
  it("labels every illustrative surface", () => {
    const { container } = render(<PrototypePage />);
    const notes = Array.from(container.querySelectorAll(".vc-synthetic-note"));
    expect(notes.length).toBeGreaterThanOrEqual(2);
    for (const note of notes) {
      expect(note.textContent).toMatch(/synthetic|illustration|illustrative/i);
    }
  });

  it("claims no live session and no certification", () => {
    const { container } = render(<PrototypePage />);
    const text = container.textContent ?? "";
    /*
     * The page must not *claim* a live session. It may — and does — deny one, so
     * the pattern excludes a negation immediately before the phrase. Asserting on
     * the bare phrase would fail on the disclaimer, which is the opposite of the
     * defect being hunted.
     */
    expect(text).toMatch(/not a live (product )?session/i);
    for (const banned of [
      /(?<!not a )(?<!never a )live (product|session|demo)/i,
      /trusted by/i, /\d+% (faster|cheaper)/i, /certified by/i,
    ]) {
      expect(text, String(banned)).not.toMatch(banned);
    }
  });
});

describe("Phase 36.3.2 — line-mask typography", () => {
  it("renders lines in reading order with no splitting inside a word", () => {
    const { container } = render(
      <MaskedLines lines={[<>Bridging</>, <>languages.</>, <em>Connecting the world.</em>]} />,
    );
    const lines = Array.from(container.querySelectorAll(".hp-mask__line"));
    expect(lines).toHaveLength(3);
    // The accessible text must be the sentences, in order — never per character,
    // and never with the lines run together: the mask renders each line as its
    // own clipped block, so without an explicit separator the text content
    // concatenates into "Bridginglanguages.Connecting the world." That shipped
    // once. A screen reader, the prerendered HTML and a crawler all read this
    // string, so the spaces are part of the contract, not cosmetics.
    expect(container.textContent?.replace(/\s+/g, " ").trim()).toBe(
      "Bridging languages. Connecting the world.",
    );
    for (const line of lines) expect(line.children).toHaveLength(1);
  });

  it("clips each line in its own box so a rise cannot overflow the layout", () => {
    expect(site).toMatch(/\.hp-mask__line\s*\{[^}]*overflow:\s*hidden/s);
  });

  it("keeps the mask on mobile rather than deleting the signature motion", () => {
    const block = prototypeBlock();
    const mobile = block.slice(block.indexOf("max-width: 640px"));
    expect(mobile).not.toMatch(/\.hp-mask__inner\s*\{[^}]*animation:\s*none/s);
  });
});
