import { describe, expect, it } from "vitest";

import { allowedRoles, headingProblems, move, overlayBox } from "../src/lib/review/geometry";
import type { Block } from "../src/lib/review/types";

const block = (over: Partial<Block> = {}): Block => ({
  id: "p1-b1",
  role: "paragraph",
  level: null,
  bbox: [72, 692, 300, 720],
  text: "x",
  artifact_kind: null,
  alt: "",
  alt_source: "",
  caption: "",
  flags: [],
  needs_review: false,
  confirmed: false,
  ...over,
});

describe("review helpers", () => {
  it("turns PDF points into percentages from the top left", () => {
    expect(overlayBox(block(), { width: 612, height: 792 })).toEqual({
      left: "11.76%",
      top: "9.09%",
      width: "37.25%",
      height: "3.54%",
    });
  });

  it("moves ids within bounds", () => {
    expect(move(["a", "b", "c"], "b", -1)).toEqual(["b", "a", "c"]);
    expect(move(["a", "b", "c"], "c", 1)).toEqual(["a", "b", "c"]);
  });

  it("keeps pictures and text apart", () => {
    expect(allowedRoles(block({ role: "figure" }))).toEqual(["figure", "artifact"]);
    expect(allowedRoles(block())).toContain("heading");
    expect(allowedRoles(block({ role: "artifact", flags: ["picture"] }))).not.toContain("paragraph");
  });

  it("explains the heading rule", () => {
    expect(headingProblems([1, 2, 2, 3])).toEqual([]);
    expect(headingProblems([2, 4])).toHaveLength(2);
  });
});
