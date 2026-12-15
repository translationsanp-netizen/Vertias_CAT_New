/**
 * Segment status counts, as the API actually returns them.
 *
 * `DocumentSummary.status_counts` is a map of workflow status to per-status volume:
 *
 *     { "draft": { "segments": 2, "words": 8 },
 *       "reviewed": { "segments": 15, "words": 77 } }
 *
 * Earlier type declarations described the values as plain numbers. Rendering one
 * directly threw React error #31 ("objects are not valid as a React child"), which
 * unmounted the whole tree and left the Reviewer Workspace and the Delivery workspace
 * showing a blank page. The helpers below accept **either** shape so a caller cannot
 * reintroduce that crash, and so an older API response still renders.
 */

export interface StatusVolume {
  segments: number;
  words: number;
}

/** A status may map to a volume object or (historically) a bare segment count. */
export type StatusCounts = Record<string, number | StatusVolume | null | undefined>;

/** Normalise one status entry to a segment count. */
export function segmentsFor(counts: StatusCounts | undefined, status: string): number {
  const value = counts?.[status];
  if (typeof value === "number") return value;
  if (value && typeof value === "object") return Number(value.segments) || 0;
  return 0;
}

/** Sum the segment counts of several statuses. */
export function segmentsForAny(counts: StatusCounts | undefined, statuses: string[]): number {
  return statuses.reduce((total, status) => total + segmentsFor(counts, status), 0);
}
