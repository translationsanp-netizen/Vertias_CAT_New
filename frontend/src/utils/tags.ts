import type { InlineTagDto } from "../types/cat";

export interface SourceToken {
  kind: "text" | "tag";
  value: string;
  canonicalTag?: string;
  tagType?: "open" | "close" | "standalone" | "placeholder";
  label?: string;
}

const TAG_TOKEN_RE = /(<\/g\d+>|<g\d+>|<x\d+\/>|<ph\d+\/>)/g;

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
