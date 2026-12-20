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
  artifact: "Decoration (not read)",
};

/** Roles a block may switch to: pictures stay pictures, text stays text. */
export function allowedRoles(block: Block): Role[] {
  const picture = block.role === "figure" || block.flags.includes("picture");
  return picture ? ["figure", "artifact"] : ["heading", "paragraph", "list_item", "caption", "artifact"];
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
