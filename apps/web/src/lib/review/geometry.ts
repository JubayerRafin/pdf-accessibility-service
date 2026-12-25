import type { Block, PagePlan, Role } from "./types";

/** Where a block sits on the page image, in percent (CSS top/left/width/height). */
export function overlayBox(block: Block, page: Pick<PagePlan, "width" | "height">) {
  const [x0, y0, x1, y1] = block.bbox;
  const pct = (v: number, of: number) => `${Math.max(0, Math.min(100, (v / of) * 100)).toFixed(2)}%`;
  return {
    left: pct(x0, page.width),
    top: pct(page.height - y1, page.height),
    width: pct(x1 - x0, page.width),
    height: pct(y1 - y0, page.height),
  };
}

/** Move one id up (-1) or down (+1) in an order. Returns a new array. */
export function move(order: string[], id: string, by: -1 | 1): string[] {
  const i = order.indexOf(id);
  const j = i + by;
  if (i < 0 || j < 0 || j >= order.length) return order;
  const next = [...order];
  [next[i], next[j]] = [next[j], next[i]];
  return next;
}

export const ROLE_LABEL: Record<Role, string> = {
  heading: "Heading",
  paragraph: "Paragraph",
  list_item: "List item",
  caption: "Caption",
  figure: "Figure",
  table: "Table",
  artifact: "Decoration (not read)",
};

/** Roles a block may switch to: pictures stay pictures, text stays text.
 * A figure the engine built from drawn shapes may hold real text, so it can go back to text. */
export function allowedRoles(block: Block): Role[] {
  if (block.table) return ["table", "paragraph"];
  if (block.flags.includes("vector_figure")) return ["figure", "paragraph", "artifact"];
  const picture = block.role === "figure" || block.flags.includes("picture");
  return picture ? ["figure", "artifact"] : ["heading", "paragraph", "list_item", "caption", "artifact"];
}

/** Whether a part may hold a heading and the text below it: text, and taller than one line. */
export function mayHoldTwoParts(block: Block): boolean {
  if (block.table || ["figure", "table", "artifact"].includes(block.role)) return false;
  const height = block.bbox[3] - block.bbox[1];
  return !block.font_size || height > 1.6 * block.font_size;
}

/** Same limits the engine uses: a figure over 40% of the page, or with more than 40 letters in it. */
export const LARGE_FIGURE_SHARE = 0.4;
export const FIGURE_TEXT_LIMIT = 40;

/** Why a person should look at this figure before approving. Empty when nothing stands out.
 * Text inside a figure is skipped by screen readers, so a figure that swallowed body text
 * would hide it. Checked here too, so older plans without the engine's flags still warn. */
export function figureWarnings(block: Block, page: Pick<PagePlan, "width" | "height">): string[] {
  if (block.role !== "figure" || block.flags.includes("decorative")) return [];
  const out: string[] = [];
  const [x0, y0, x1, y1] = block.bbox;
  const share = (Math.max(0, x1 - x0) * Math.max(0, y1 - y0)) / Math.max(page.width * page.height, 1);
  if (share > LARGE_FIGURE_SHARE || block.flags.includes("large_figure"))
    out.push(
      `It covers ${Math.round(share * 100)}% of the page. Check that no body text is hidden inside it.`,
    );
  const letters = block.text.replace(/\s/g, "").length;
  if (letters > FIGURE_TEXT_LIMIT || block.flags.includes("figure_has_text"))
    out.push(
      "It holds text that a screen reader will skip. If that text is meant to be read, change it to Paragraph.",
    );
  return out;
}

/** The PDF/UA heading rule the engine applies: the first heading is H1, levels never skip deeper. */
export function headingProblems(levels: number[]): string[] {
  const out: string[] = [];
  levels.forEach((lvl, i) => {
    if (i === 0 && lvl !== 1) out.push("The first heading will become H1.");
    if (i > 0 && lvl > levels[i - 1] + 1)
      out.push(`Heading ${i + 1} skips a level; it will become H${levels[i - 1] + 1}.`);
  });
  return out;
}
