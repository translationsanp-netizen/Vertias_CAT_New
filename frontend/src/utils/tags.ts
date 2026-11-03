import type { InlineTagDto, TrackedChangeDto } from "../types/cat";

export interface SourceToken {
  kind: "text" | "tag";
  value: string;
  canonicalTag?: string;
  tagType?: "open" | "close" | "standalone" | "placeholder";
  label?: string;
}

const TAG_TOKEN_RE = /(<\/g\d+>|<g\d+>|<x\d+\/>|<ph\d+\/>)/g;
const WORD_OR_SPACE_RE = /\s+|[^\s]+/g;

export interface RedlineSpanRun {
  kind: "unchanged" | "delete" | "insert";
  taggedText: string;
  change?: TrackedChangeDto;
}

/**
 * Mirrors backend `tokenize_tagged_text` 1-to-1 so `token_start` / `token_end`
 * indices on `SegmentTrackedChange` map directly onto canonical AST units.
 */
export function tokenizeAstUnits(taggedText: string): string[] {
  if (!taggedText) return [];
  const units: string[] = [];
  const parts = taggedText.split(TAG_TOKEN_RE);
  for (const part of parts) {
    if (!part) continue;
    if (part.startsWith("<") && part.endsWith(">") && /^<\/?(g|x|ph)\d+\/?>$/.test(part)) {
      units.push(part);
    } else {
      const words = part.match(WORD_OR_SPACE_RE) || [];
      units.push(...words);
    }
  }
  return units;
}

/**
 * Interleaves active `pending` tracked changes into `targetText` at their exact
 * AST token spans while keeping every `<gN>`, `</gN>`, `<xN/>`, `<phN/>` intact.
 */
export function buildPendingRedlineRuns(
  targetText: string,
  trackedChanges: TrackedChangeDto[] = []
): RedlineSpanRun[] {
  const pending = trackedChanges
    .filter((c) => c.status === "pending")
    .slice()
    .sort(
      (a, b) =>
        a.token_start - b.token_start ||
        a.token_end - b.token_end ||
        a.ordinal_in_batch - b.ordinal_in_batch
    );

  if (pending.length === 0) {
    return targetText ? [{ kind: "unchanged", taggedText: targetText }] : [];
  }

  const units = tokenizeAstUnits(targetText);
  const runs: RedlineSpanRun[] = [];
  let cursor = 0;

  for (const ch of pending) {
    const start = Math.max(cursor, Math.min(ch.token_start, units.length));
    const end = Math.max(start, Math.min(ch.token_end, units.length));
    if (start > cursor) {
      runs.push({
        kind: "unchanged",
        taggedText: units.slice(cursor, start).join(""),
      });
    }
    if (ch.before_fragment) {
      runs.push({
        kind: "delete",
        taggedText: ch.before_fragment,
        change: ch,
      });
    }
    if (ch.after_fragment) {
      runs.push({
        kind: "insert",
        taggedText: ch.after_fragment,
        change: ch,
      });
    }
    cursor = end;
  }

  if (cursor < units.length) {
    runs.push({
      kind: "unchanged",
      taggedText: units.slice(cursor).join(""),
    });
  }

  return runs;
}

export function tokenizeTaggedText(
  taggedText: string,
  tagSpecs: InlineTagDto[] = []
): SourceToken[] {
  const specMap = new Map<string, InlineTagDto>();
  for (const spec of tagSpecs) {
    const tokenStr = canonicalTagSyntax(spec);
    specMap.set(tokenStr, spec);
  }

  const parts = taggedText.split(TAG_TOKEN_RE);
  const tokens: SourceToken[] = [];
  for (const part of parts) {
    if (!part) continue;
    if (part.startsWith("<") && part.endsWith(">")) {
      const spec = specMap.get(part);
      let tagType: SourceToken["tagType"] = "standalone";
      if (part.startsWith("</g")) tagType = "close";
      else if (part.startsWith("<g")) tagType = "open";
      else if (part.startsWith("<ph")) tagType = "placeholder";

      tokens.push({
        kind: "tag",
        value: part,
        canonicalTag: part,
        tagType,
        label: spec?.raw_placeholder || spec?.display_label || part,
      });
    } else {
      tokens.push({ kind: "text", value: part });
    }
  }
  return tokens;
}

export function canonicalTagSyntax(spec: InlineTagDto): string {
  if (spec.tag_type === "open") return `<${spec.tag_id}>`;
  if (spec.tag_type === "close") return `</${spec.tag_id}>`;
  return `<${spec.tag_id}/>`;
}

export function findMissingCanonicalTags(
  tagSpecs: InlineTagDto[],
  targetText: string
): string[] {
  const present = new Set(targetText.match(TAG_TOKEN_RE) || []);
  const missing: string[] = [];
  for (const spec of tagSpecs) {
    const tok = canonicalTagSyntax(spec);
    if (!present.has(tok)) {
      missing.push(tok);
    }
  }
  return missing;
}

export function makeIdempotencyKey(segmentId: string, baseRev: number): string {
  const rand = Math.random().toString(36).slice(2, 10);
  return `ui-${segmentId.slice(0, 8)}-r${baseRev}-${Date.now()}-${rand}`;
}
