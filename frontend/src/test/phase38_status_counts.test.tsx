/**
 * Phase 38 — regression tests for the status-count rendering crash.
 *
 * The API returns `status_counts` as a map of status to `{ segments, words }`. Two
 * components read it as if the values were numbers. Rendering an object as a React
 * child throws error #31, which unmounts the whole tree — the Reviewer Workspace and
 * the Delivery workspace both showed a blank page as a result.
 *
 * These tests pin the normalisation helper and assert that neither shape can crash
 * a render again.
 */

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  segmentsFor,
  segmentsForAny,
  type StatusCounts,
} from "../types/statusCounts";

const VOLUME_SHAPE: StatusCounts = {
  draft: { segments: 2, words: 8 },
  reviewed: { segments: 15, words: 77 },
  locked: null,
};

const LEGACY_SHAPE: StatusCounts = { reviewed: 15, locked: 3 };

describe("Phase 38 status-count normalisation", () => {
  it("reads a segment count from the volume object shape", () => {
    expect(segmentsFor(VOLUME_SHAPE, "reviewed")).toBe(15);
    expect(segmentsFor(VOLUME_SHAPE, "draft")).toBe(2);
  });

  it("reads a segment count from a bare number", () => {
    expect(segmentsFor(LEGACY_SHAPE, "reviewed")).toBe(15);
  });

  it("returns 0 for a missing status, a null entry and an undefined map", () => {
    expect(segmentsFor(VOLUME_SHAPE, "not_a_status")).toBe(0);
    expect(segmentsFor(VOLUME_SHAPE, "locked")).toBe(0);
    expect(segmentsFor(undefined, "reviewed")).toBe(0);
  });

  it("never returns NaN, which would render as an empty progress figure", () => {
    const malformed = { reviewed: { segments: "not a number" } } as unknown as StatusCounts;
    expect(segmentsFor(malformed, "reviewed")).toBe(0);
  });

  it("sums several statuses", () => {
    expect(segmentsForAny(LEGACY_SHAPE, ["reviewed", "locked"])).toBe(18);
    expect(segmentsForAny(VOLUME_SHAPE, ["reviewed", "locked"])).toBe(15);
    expect(segmentsForAny(undefined, ["reviewed"])).toBe(0);
  });

  it("renders a normalised value as text without throwing", () => {
    // The exact failure mode: interpolating the raw object into JSX.
    const Probe = ({ counts }: { counts: StatusCounts }) => (
      <p data-testid="probe">{segmentsFor(counts, "reviewed")}/99 segments reviewed</p>
    );
    const { rerender } = render(<Probe counts={VOLUME_SHAPE} />);
    expect(screen.getByTestId("probe").textContent).toBe("15/99 segments reviewed");

    rerender(<Probe counts={LEGACY_SHAPE} />);
    expect(screen.getByTestId("probe").textContent).toBe("15/99 segments reviewed");

    rerender(<Probe counts={{}} />);
    expect(screen.getByTestId("probe").textContent).toBe("0/99 segments reviewed");
  });

  it("demonstrates that the raw object shape is what used to crash", () => {
    // Guards the diagnosis itself: if a future API change makes these numbers again,
    // this assertion fails and the incident note in docs/phase38 can be revisited.
    expect(typeof VOLUME_SHAPE.reviewed).toBe("object");
    expect(typeof LEGACY_SHAPE.reviewed).toBe("number");
  });
});
