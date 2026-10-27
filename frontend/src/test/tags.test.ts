import { describe, expect, it } from "vitest";
import { findMissingCanonicalTags, tokenizeTaggedText } from "../utils/tags";
import type { InlineTagDto } from "../types/cat";

describe("inline tag tokenizer and missing tag detector", () => {
  const specs: InlineTagDto[] = [
    { tag_id: "g1", tag_type: "open", pair_id: "g1", display_label: "bold", raw_placeholder: null },
    { tag_id: "ph1", tag_type: "placeholder", pair_id: null, display_label: "{amount}", raw_placeholder: "{amount}" },
    { tag_id: "g1", tag_type: "close", pair_id: "g1", display_label: "bold", raw_placeholder: null },
  ];

  it("tokenizes text and inline tags cleanly", () => {
    const tokens = tokenizeTaggedText("Pay <g1><ph1/></g1> today.", specs);
    expect(tokens.map((t) => t.kind)).toEqual(["text", "tag", "tag", "tag", "text"]);
    expect(tokens[2].tagType).toBe("placeholder");
    expect(tokens[2].label).toBe("{amount}");
  });

  it("detects missing canonical tags accurately", () => {
    expect(findMissingCanonicalTags(specs, "Payez <g1>montant</g1>.")).toEqual(["<ph1/>"]);
    expect(findMissingCanonicalTags(specs, "Payez <g1><ph1/></g1>.")).toEqual([]);
  });
});
