import { describe, expect, it } from "vitest";

import { kindLabel, readAloudSummary } from "../src/components/review/ReadAloud";
import {
  allowedRoles,
  figureWarnings,
  headingProblems,
  mayHoldTwoParts,
  move,
  overlayBox,
} from "../src/lib/review/geometry";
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

  it("offers Split only for text of more than one line", () => {
    expect(mayHoldTwoParts(block({ font_size: 11 }))).toBe(true); // 28 points tall
    expect(mayHoldTwoParts(block({ font_size: 11, bbox: [72, 692, 300, 704] }))).toBe(false);
    expect(mayHoldTwoParts(block({ role: "figure" }))).toBe(false);
    expect(mayHoldTwoParts(block({ role: "artifact" }))).toBe(false);
  });

  it("lets a drawn figure go back to text", () => {
    expect(allowedRoles(block({ role: "figure", flags: ["vector_figure"] }))).toContain("paragraph");
  });

  it("lets a table be read as text and back, nothing else", () => {
    const table = {
      rows: 3,
      cols: 2,
      header_rows: 1,
      row_headers: false,
      header_source: "bold",
      cells: [],
      continues: null,
    };
    expect(allowedRoles(block({ role: "table", table }))).toEqual(["table", "paragraph"]);
    expect(allowedRoles(block({ role: "paragraph", table }))).toEqual(["table", "paragraph"]);
  });

  it("warns about a figure that covers the page or holds text", () => {
    const page = { width: 612, height: 792 };
    expect(figureWarnings(block({ role: "figure", text: "" }), page)).toEqual([]);
    const big = block({ role: "figure", bbox: [36, 36, 576, 756], text: "" });
    expect(figureWarnings(big, page)[0]).toMatch(/covers \d+% of the page/);
    const wordy = block({ role: "figure", text: "Residents checked the budget for next year as promised." });
    expect(figureWarnings(wordy, page)[0]).toMatch(/screen reader will skip/);
    expect(
      figureWarnings(block({ role: "figure", bbox: [36, 36, 576, 756], flags: ["decorative"] }), page),
    ).toEqual([]);
    expect(
      figureWarnings(block({ text: "a long paragraph of body text that is read aloud as normal" }), page),
    ).toEqual([]);
  });

  it("explains the heading rule", () => {
    expect(headingProblems([1, 2, 2, 3])).toEqual([]);
    expect(headingProblems([2, 4])).toHaveLength(2);
  });
});

describe("read-aloud view", () => {
  const line = (kind: string, text: string, more: object = {}) => ({
    kind,
    page: 0,
    text,
    header: false,
    empty: !text,
    depth: 0,
    odd: false,
    ...more,
  });

  it("names each kind of line the way a reviewer says it", () => {
    expect(kindLabel(line("H2", "Agenda"))).toBe("Heading 2");
    expect(kindLabel(line("TR", "Item | Time", { header: true }))).toBe("Header row");
    expect(kindLabel(line("TR", "1 | 2:00"))).toBe("Table row");
    expect(kindLabel(line("Figure", "Seal"))).toBe("Picture");
    expect(kindLabel(line("Span", "x"))).toBe("Span");
  });

  it("counts what a screen reader user would trip over", () => {
    const s = readAloudSummary([
      line("H1", "Agenda"),
      line("Figure", "Description needed"),
      line("Figure", ""),
      line("P", ""),
      line("LI", "Legisla\ufffdve", { odd: true }),
    ]);
    expect(s).toEqual({ headings: 1, undescribed: 2, empty: 1, odd: 1 });
  });
});
