import { COPY, WEIGHT } from "./copy";
import type { CheckId, CheckResult, ContentFacts, Status, StructureFacts } from "./types";

export const plural = (n: number, one: string, many?: string) =>
  `${n} ${n === 1 ? one : (many ?? one + "s")}`;
const isAre = (n: number) => (n === 1 ? "is" : "are");
const hasHave = (n: number) => (n === 1 ? "has" : "have");

const FILE_LIKE = /\.(pdf|docx?|pptx?|xlsx?|indd|tmp)$/i;
export function looksLikeFileName(title: string): boolean {
  return FILE_LIKE.test(title) || (/^[\w.-]+$/.test(title) && /[_.]/.test(title));
}

/** Pages whose content uses MCIDs that the structure tree never points to. */
function orphanPages(s: StructureFacts, c: ContentFacts): string[] {
  if (!s.structMcids.size && !Object.keys(c.mcidsByPage).length) return [];
  return Object.entries(c.mcidsByPage)
    .filter(([pg, ids]) => ids.some((id) => !s.structMcids.has(`${pg}:${id}`)))
    .map(([pg]) => pg);
}

/** Text inside a Figure counts once it passes this many characters (spaces left out). */
export const FIGURE_TEXT_LIMIT = 40;
/** A figure that holds this share of the document's text is hiding body text, not labels. */
export const FIGURE_TEXT_SHARE = 0.25;

/** How much text is tagged inside pictures, where a screen reader skips it. */
export function hiddenText(
  s: StructureFacts,
  c: ContentFacts,
): { status: Status; detail: string; chars: number } {
  let chars = 0;
  for (const k of s.figureMcids) chars += c.textByMcid[k] ?? 0;
  if (chars <= FIGURE_TEXT_LIMIT) return { status: "pass", detail: "", chars };
  const share = c.chars ? chars / c.chars : 0;
  const pct = Math.round(share * 100);
  if (chars > 200 && share >= FIGURE_TEXT_SHARE)
    return {
      status: "fail",
      chars,
      detail: `${pct}% of the text (${plural(chars, "character")}) is tagged inside pictures, so a screen reader skips it and reads only the picture's description. That text should be tagged as text.`,
    };
  return {
    status: "warn",
    chars,
    detail: `${plural(chars, "character")} of text ${chars === 1 ? "is" : "are"} tagged inside pictures and will not be read aloud. Check that this is only labels the description covers.`,
  };
}

export function buildChecks(s: StructureFacts | null, c: ContentFacts): CheckResult[] {
  const out: CheckResult[] = [];
  const add = (id: CheckId, status: Status, detail: string) =>
    out.push({ id, status, detail, weight: WEIGHT[id], ...COPY[id] });
  const unknown = !s;
  const tagged = s ? s.marked && s.hasRoot : !!c.marked;

  // Tagged
  if (!s)
    add(
      "tagged",
      tagged ? "pass" : "unknown",
      tagged
        ? "The file says it is tagged. The tag tree could not be read in detail."
        : "The structure of this file could not be read.",
    );
  else if (s.marked && s.hasRoot)
    add(
      "tagged",
      "pass",
      `Found a tag tree with ${plural(s.nodes, "tag")}${s.truncated ? " (stopped counting at 200,000)" : ""}.`,
    );
  else if (s.hasRoot)
    add(
      "tagged",
      "warn",
      "A tag tree exists, but the file does not declare itself as tagged, so some readers ignore it.",
    );
  else
    add("tagged", "fail", "No tags found. A screen reader has to guess the order and meaning of everything.");

  // Text layer
  const scanNote = c.scanCount < c.total ? ` (checked the first ${c.scanCount} of ${c.total} pages)` : "";
  const textPages = c.scanCount - c.imageOnlyPages - c.emptyPages;
  if (c.imageOnlyPages && textPages <= 0)
    add("text", "fail", `Every page is a picture with no readable text${scanNote}. This looks like a scan.`);
  else if (c.imageOnlyPages)
    add(
      "text",
      "fail",
      `${plural(c.imageOnlyPages, "page")} ${isAre(c.imageOnlyPages)} only a picture: page ${c.imageOnlyList.join(", ")}${c.imageOnlyPages > c.imageOnlyList.length ? " and more" : ""}${scanNote}.`,
    );
  else if (c.chars === 0) add("text", "fail", "No readable text was found on any page.");
  else add("text", "pass", `Readable text found on every page that has content${scanNote}.`);

  // Unicode
  if (c.chars < 20) add("unicode", "na", "No text to check.");
  else {
    const r = c.badChars / c.chars;
    if (r > 0.05)
      add("unicode", "fail", `About ${Math.round(r * 100)}% of the characters don't map to real letters.`);
    else if (r > 0.02)
      add(
        "unicode",
        "warn",
        `${plural(c.badChars, "character")} don't map to real letters, often symbols or icons.`,
      );
    else
      add(
        "unicode",
        "pass",
        c.badChars
          ? `The text maps to real characters, apart from ${plural(c.badChars, "symbol")}.`
          : "The text maps to real characters.",
      );
  }

  // Title, display, metadata
  const title = c.title || s?.infoTitle || "";
  const short = (t: string) => (t.length > 90 ? t.slice(0, 90) + "…" : t);
  if (title && looksLikeFileName(title))
    add("title", "warn", `The title looks like a file name: "${short(title)}"`);
  else if (title) add("title", "pass", `Title: "${short(title)}"`);
  else add("title", "fail", "No title set. Readers will announce the file name instead.");
  if (!s) add("displayTitle", "unknown", "Could not read the viewer settings.");
  else if (!title) add("displayTitle", "fail", "There is no title to show.");
  else
    add(
      "displayTitle",
      s.displayDocTitle ? "pass" : "fail",
      s.displayDocTitle
        ? "Viewers are told to show the title."
        : "Viewers will show the file name, not the title.",
    );
  if (!s) add("metadata", "unknown", "Could not read the metadata.");
  else if (!s.hasXmp) add("metadata", "fail", "The file has no XMP metadata stream.");
  else if (!c.xmpTitle) add("metadata", "fail", "The XMP metadata has no title.");
  else add("metadata", "pass", "The title is in the XMP metadata.");

  // Language
  if (!s) add("lang", "unknown", "Could not read the document language.");
  else if (s.lang)
    add(
      "lang",
      "pass",
      s.lang === "(protected)"
        ? "A language is set (the file is protected, so its value can't be shown)."
        : `Language: ${s.lang}`,
    );
  else add("lang", "fail", "No document language set.");

  // Permissions
  if (!s) add("permissions", "unknown", "Could not read the security settings.");
  else if (!s.encrypted) add("permissions", "pass", "The file has no security restrictions.");
  else
    add(
      "permissions",
      s.accessibilityAllowed ? "pass" : "fail",
      s.accessibilityAllowed
        ? "The file is protected but allows screen readers to read it."
        : "The security settings stop screen readers from reading the content.",
    );

  // Structure: content in tags, suspects, roles, lists
  if (!s || !tagged)
    add(
      "contentTagged",
      unknown ? "unknown" : "fail",
      unknown ? "Could not read the tags." : "Nothing on the pages is tagged.",
    );
  else if (s.pagesUntagged)
    add(
      "contentTagged",
      "fail",
      `${s.pagesUntagged} of ${plural(s.pagesWithContent, "page")} with content ${hasHave(s.pagesUntagged)} no link to the tags.`,
    );
  else if (orphanPages(s, c).length) {
    const op = orphanPages(s, c);
    add(
      "contentTagged",
      "fail",
      `Some tagged content on ${plural(op.length, "page")} is not connected to the tag tree, so a screen reader skips it.`,
    );
  } else if (c.unmarkedPages)
    add(
      "contentTagged",
      "fail",
      `Some content is neither tagged nor marked as decoration on ${plural(c.unmarkedPages, "page")}: page ${c.unmarkedList.join(", ")}${c.unmarkedPages > c.unmarkedList.length ? " and more" : ""}${scanNote}.`,
    );
  else add("contentTagged", "pass", "Every page with content is linked to the tags.");
  if (!s || !tagged) add("suspects", "na", "No tags to check.");
  else
    add(
      "suspects",
      s.suspects ? "fail" : "pass",
      s.suspects ? "The file marks its own tags as suspect." : "The tags are not marked as suspect.",
    );
  if (!s || !tagged) add("roles", "na", "No tags to check.");
  else if (s.customUnmapped.length)
    add(
      "roles",
      "fail",
      `Unmapped tag names: ${s.customUnmapped.slice(0, 6).join(", ")}${s.customUnmapped.length > 6 ? "…" : ""}.`,
    );
  else add("roles", "pass", "Every tag is a standard tag or mapped to one.");
  if (!s || !tagged || !s.lists)
    add("lists", "na", tagged ? "No tagged lists." : "Lists can't be found without tags.");
  else
    add(
      "lists",
      s.listsBadStructure ? "fail" : "pass",
      s.listsBadStructure
        ? `${s.listsBadStructure} of ${plural(s.lists, "list")} ${isAre(s.listsBadStructure)} not built from list items with a label and body.`
        : `${plural(s.lists, "list")}, all built from list items.`,
    );

  // Pictures
  if (!s)
    add(
      "alt",
      c.images ? "unknown" : "na",
      c.images ? "Could not read picture descriptions." : "No pictures found.",
    );
  else if (!tagged) {
    if (c.images)
      add(
        "alt",
        "fail",
        `${plural(c.images, "picture")} found, and none can have a description because the file has no tags.`,
      );
    else add("alt", "na", "No pictures found.");
  } else {
    const missing = s.figuresNoAlt + s.formulasNoAlt;
    const total = s.figures + s.formulas;
    const what = s.formulas ? "tagged pictures and formulas" : "tagged pictures";
    const one = s.formulas ? "tagged formula" : "tagged picture";
    // Text tagged inside a picture is skipped: a screen reader reads the description instead.
    const hidden = hiddenText(s, c);
    let status: Status | null = null,
      detail = "";
    if (missing && total === 1) [status, detail] = ["fail", `The ${one} has no description.`];
    else if (missing)
      [status, detail] = ["fail", `${missing} of ${total} ${what} ${hasHave(missing)} no description.`];
    else if (total === 1) [status, detail] = ["pass", `The ${one} has a description.`];
    else if (total) [status, detail] = ["pass", `All ${total} ${what} have descriptions.`];
    if (status && hidden.status !== "pass") {
      if (hidden.status === "fail" || status === "pass") status = hidden.status;
      detail += ` ${hidden.detail}`;
    }
    if (status) add("alt", status, detail);
    else if (c.images)
      add(
        "alt",
        "warn",
        `${plural(c.images, "picture")} drawn on the pages, but none is tagged as a figure. That is fine only if they are all decorative.`,
      );
    else add("alt", "na", "No pictures found.");
  }

  // Headings
  if (!s) add("headings", "unknown", "Could not read the headings.");
  else if (!tagged) add("headings", "fail", "No tags, so there are no headings to jump between.");
  else if (s.headings.length) add("headings", "pass", `Found ${plural(s.headings.length, "heading")}.`);
  else add("headings", c.total > 1 ? "fail" : "warn", "The tags contain no headings.");
  const lv = s ? s.headings.filter((h) => h > 0) : [];
  if (lv.length < 2) add("headingOrder", "na", "Fewer than two numbered headings.");
  else {
    // The first numbered heading should be H1, and no level may be skipped after that.
    let prev = 0,
      skips = 0,
      example = "";
    for (const h of lv) {
      if (h > prev + 1) {
        skips++;
        if (!example) example = prev ? `H${prev} to H${h}` : `the first heading is H${h}`;
      }
      prev = h;
    }
    add(
      "headingOrder",
      skips ? "warn" : "pass",
      skips
        ? `${plural(skips, "jump")} in heading level, for example ${example}.`
        : "Heading levels go in order.",
    );
  }

  // Tables
  if (!s || !tagged || !s.tables) {
    const note = tagged ? "No tagged tables." : "Tables can't be found without tags.";
    add("tables", "na", note);
    add("tableStructure", "na", note);
    add("tableScope", "na", note);
  } else {
    add(
      "tables",
      s.tablesWithoutTH ? "fail" : "pass",
      s.tablesWithoutTH
        ? `${s.tablesWithoutTH} of ${plural(s.tables, "table")} ${hasHave(s.tablesWithoutTH)} no header cells.`
        : `${plural(s.tables, "table")}, all with header cells.`,
    );
    add(
      "tableStructure",
      s.tablesBadStructure ? "fail" : "pass",
      s.tablesBadStructure
        ? `${s.tablesBadStructure} of ${plural(s.tables, "table")} ${isAre(s.tablesBadStructure)} not built from rows and cells.`
        : "Every table is built from rows and cells.",
    );
    if (!s.th) add("tableScope", "na", "No header cells to check.");
    else
      add(
        "tableScope",
        s.thNoScope ? "warn" : "pass",
        s.thNoScope
          ? `${s.thNoScope} of ${plural(s.th, "header cell")} don't say whether they label a row or a column.`
          : "Every header cell says what it labels.",
      );
  }

  // Links
  if (!s || !s.linkAnnots) {
    add("linkTags", "na", "No links found.");
    add("linkText", "na", "No links found.");
  } else {
    if (!tagged) add("linkTags", "fail", `${plural(s.linkAnnots, "link")} found, and the file has no tags.`);
    else
      add(
        "linkTags",
        s.linkAnnotsUntagged ? "fail" : "pass",
        s.linkAnnotsUntagged
          ? `${s.linkAnnotsUntagged} of ${plural(s.linkAnnots, "link")} ${isAre(s.linkAnnotsUntagged)} not in the tags.`
          : `All ${plural(s.linkAnnots, "link")} are tagged.`,
      );
    add(
      "linkText",
      s.linkAnnotsNoContents ? "fail" : "pass",
      s.linkAnnotsNoContents
        ? `${s.linkAnnotsNoContents} of ${plural(s.linkAnnots, "link")} ${hasHave(s.linkAnnotsNoContents)} no description.`
        : `All ${plural(s.linkAnnots, "link")} have a description.`,
    );
  }

  // Bookmarks
  if (!s) add("bookmarks", "unknown", "Could not read bookmarks.");
  else if (c.total > 20)
    add(
      "bookmarks",
      s.hasOutline ? "pass" : "fail",
      s.hasOutline ? "Bookmarks are present." : `No bookmarks in a ${c.total}-page document.`,
    );
  else
    add(
      "bookmarks",
      "na",
      s.hasOutline
        ? "Bookmarks are present (not required for short files)."
        : `Not needed for a ${plural(c.total, "page")} document.`,
    );

  // Forms and tab order
  if (!s || !s.pagesWithAnnots) add("tabOrder", "na", "No links or form fields on the pages.");
  else
    add(
      "tabOrder",
      s.pagesAnnotsNoTabs ? "fail" : "pass",
      s.pagesAnnotsNoTabs
        ? `${s.pagesAnnotsNoTabs} of ${plural(s.pagesWithAnnots, "page")} with links or fields ${s.pagesAnnotsNoTabs === 1 ? "does" : "do"} not follow the reading order.`
        : "Pages with links or fields follow the reading order.",
    );
  if (!s || !s.fields) add("formFields", "na", "No fillable form fields.");
  else
    add(
      "formFields",
      s.fieldsNoTU ? "fail" : "pass",
      s.fieldsNoTU
        ? `${s.fieldsNoTU} of ${plural(s.fields, "field")} ${hasHave(s.fieldsNoTU)} no description.`
        : `All ${plural(s.fields, "field")} have descriptions.`,
    );
  if (!s || !s.widgets) add("formTags", "na", "No form fields on the pages.");
  else if (!tagged)
    add("formTags", "fail", `${plural(s.widgets, "form field")} found, and the file has no tags.`);
  else
    add(
      "formTags",
      s.widgetsUntagged ? "fail" : "pass",
      s.widgetsUntagged
        ? `${s.widgetsUntagged} of ${plural(s.widgets, "form field")} ${isAre(s.widgetsUntagged)} not in the tags.`
        : "Every form field is tagged.",
    );

  // Fonts
  if (!s) add("fonts", "unknown", "Could not read the fonts.");
  else if (!s.fonts) add("fonts", "na", "No fonts used.");
  else
    add(
      "fonts",
      s.fontsNotEmbedded ? "fail" : "pass",
      s.fontsNotEmbedded
        ? `${s.fontsNotEmbedded} of ${plural(s.fonts, "font")} ${isAre(s.fontsNotEmbedded)} not embedded: ${s.fontNamesNotEmbedded.join(", ")}.`
        : `All ${plural(s.fonts, "font")} are embedded.`,
    );

  // Checks the backup reader could not answer are never guessed.
  if (s?.unavailable.length) {
    const why = "This part of the file could not be read, so it was not checked.";
    for (const c of out)
      if (s.unavailable.includes(c.id) && c.status !== "na") {
        c.status = "unknown";
        c.detail = why;
      }
  }

  return out;
}

/** Checks a reader must answer before any score is honest. */
const CORE: CheckId[] = ["tagged", "text", "permissions"];
/** Above this share of unchecked weight, no score is shown at all. */
export const MAX_UNCHECKED_SHARE = 0.2;

export interface Score {
  /** null when too much could not be checked for a number to mean anything. */
  pct: number | null;
  grade: string;
  /** Share of the scoring weight that was checked, 0 to 100. */
  coverage: number;
}

/**
 * A check that couldn't run counts as not passed: it stays in the total and earns nothing, so
 * the score is a floor and never rises because something was skipped. With a core check
 * unchecked, or more than a fifth of the weight unchecked, there is no score.
 */
export function score(checks: CheckResult[]): Score {
  let got = 0,
    max = 0,
    missing = 0;
  for (const ch of checks) {
    if (ch.status === "na") continue;
    max += ch.weight;
    if (ch.status === "unknown") missing += ch.weight;
    else got += ch.status === "pass" ? ch.weight : ch.status === "warn" ? ch.weight / 2 : 0;
  }
  const coverage = max ? Math.round(((max - missing) / max) * 100) : 0;
  const coreMissing = checks.some((x) => CORE.includes(x.id) && x.status === "unknown");
  if (!max || coreMissing || missing / max > MAX_UNCHECKED_SHARE)
    return { pct: null, grade: "Not enough of this file could be checked to give a score", coverage };
  let pct = Math.round((got / max) * 100);
  // A file a screen reader can't use at all never scores well.
  const hard = checks.find(
    (x) => (x.id === "tagged" || x.id === "text" || x.id === "permissions") && x.status === "fail",
  );
  if (hard) pct = Math.min(pct, 49);
  let grade =
    pct >= 90 ? "Few common problems found" : pct >= 60 ? "Some problems found" : "Serious problems found";
  if (missing) grade += ` in the ${coverage}% that could be checked`;
  return { pct, grade, coverage };
}
