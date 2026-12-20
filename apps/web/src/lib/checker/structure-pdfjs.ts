import type { PdfjsOptions } from "./content";
import { PAGE_SCAN_LIMIT, mcidKey } from "./content";
import { FONT_LIMIT, NODE_LIMIT, STD, isPlaceholderAlt } from "./structure";
import type { CheckId, StructureFacts } from "./types";

type PdfjsModule = typeof import("pdfjs-dist");

/** A node of pdf.js's per-page structure tree (page.getStructTree()). */
interface TreeNode {
  role?: string;
  type?: string;
  id?: string;
  alt?: string;
  lang?: string;
  scope?: string;
  children?: TreeNode[];
}

interface AnnotationData {
  subtype?: string;
  structParent?: number;
  contentsObj?: { str?: string };
  alternativeText?: string;
  fieldType?: string;
  pushButton?: boolean;
  id?: string;
}

export { mcidKey };

const kidsOf = (n: TreeNode) => (n.children ?? []).filter((c) => !!c.role);
const rolesOf = (n: TreeNode) => kidsOf(n).map((c) => c.role!);

function tableOk(t: TreeNode): boolean {
  const kids = kidsOf(t);
  for (const c of kids) {
    if (c.role === "Caption") continue;
    if (c.role === "THead" || c.role === "TBody" || c.role === "TFoot") {
      if (!rolesOf(c).every((x) => x === "TR")) return false;
      for (const tr of kidsOf(c)) if (!rolesOf(tr).every((x) => x === "TH" || x === "TD")) return false;
    } else if (c.role === "TR") {
      if (!rolesOf(c).every((x) => x === "TH" || x === "TD")) return false;
    } else return false;
  }
  return kids.length > 0;
}

function listOk(l: TreeNode): boolean {
  const kids = kidsOf(l);
  if (!kids.length) return false;
  for (const c of kids) {
    if (c.role === "Caption" || c.role === "L") continue;
    if (c.role !== "LI") return false;
    if (!rolesOf(c).every((x) => x === "Lbl" || x === "LBody")) return false;
  }
  return true;
}

/**
 * Backup structure reader built only on pdf.js's public API. pdf.js already reads every file
 * the checker accepts, including encrypted files, compressed object streams and files with a
 * broken cross-reference table, and it costs no extra download because the checker loads it
 * anyway. It sees the tag tree page by page, so an element that spans pages is counted once
 * per page, and it can't see each page's tab order setting, which is reported as not checked.
 */
export async function structureFromPdfjs(
  bytes: Uint8Array,
  pdfjs: PdfjsModule,
  opts: PdfjsOptions = {},
): Promise<StructureFacts> {
  const task = pdfjs.getDocument({
    data: bytes,
    cMapUrl: opts.cMapUrl,
    cMapPacked: true,
    wasmUrl: opts.wasmUrl,
    ...(opts.useWorkerFetch !== undefined ? { useWorkerFetch: opts.useWorkerFetch } : {}),
    // No standard font data on purpose: a font that is not in the file then shows up as
    // missing, which is what the font check needs to know.
    disableFontFace: true,
    useSystemFonts: false,
    fontExtraProperties: true,
    stopAtErrors: false,
    verbosity: 0,
  });
  try {
    const pdf = await task.promise;
    const unavailable = new Set<CheckId>();
    const md = await pdf.getMetadata().catch(() => null);
    const info = (md?.info ?? {}) as Record<string, unknown>;
    const encrypted = !!info.EncryptFilterName;
    const perms = (await pdf.getPermissions().catch(() => null)) as Iterable<number> | null;
    // Bit 10 (512) lets assistive technology extract content. pdf.js lists the allowed bits,
    // or gives null when nothing is restricted.
    const accessibilityAllowed = !perms || [...perms].includes(512);
    const mi = (await pdf.getMarkInfo().catch(() => null)) as unknown;
    const markGet = (k: string) =>
      mi instanceof Map
        ? !!mi.get(k)
        : !!(mi && typeof mi === "object" && (mi as Record<string, unknown>)[k]);
    const vp = (await pdf.getViewerPreferences().catch(() => null)) as unknown;
    const displayDocTitle =
      vp instanceof Map
        ? vp.get("DisplayDocTitle") === true
        : !!(vp && typeof vp === "object" && (vp as Record<string, unknown>).DisplayDocTitle === true);
    const outline = await pdf.getOutline().catch(() => null);

    const roles: Record<string, number> = {};
    const customUnmapped = new Set<string>();
    const headings: number[] = [];
    const structMcids = new Set<string>();
    const figureMcids = new Set<string>();
    let figures = 0,
      figuresNoAlt = 0,
      formulas = 0,
      formulasNoAlt = 0,
      tables = 0,
      tablesWithoutTH = 0,
      tablesBadStructure = 0,
      th = 0,
      thNoScope = 0,
      lists = 0,
      listsBadStructure = 0,
      linkElements = 0,
      nodes = 0,
      truncated = false,
      anyTree = false;
    let pagesWithAnnots = 0,
      linkAnnots = 0,
      linkAnnotsNoContents = 0,
      linkAnnotsUntagged = 0,
      widgets = 0,
      widgetsUntagged = 0,
      fields = 0,
      fieldsNoTU = 0,
      pagesWithContent = 0,
      pagesNoTree = 0,
      fonts = 0,
      fontsNotEmbedded = 0;
    const fontSeen = new Set<string>();
    const fontNamesNotEmbedded = new Set<string>();
    const fontOp = pdfjs.OPS.setFont;

    const walk = (n: TreeNode, table: { th: number } | null, fig = false) => {
      if (!n.role) {
        if (n.type === "content" && n.id) {
          const k = mcidKey(n.id);
          if (k && structMcids.size < 200_000) structMcids.add(k);
          if (k && fig && figureMcids.size < 200_000) figureMcids.add(k);
        }
        return;
      }
      if (++nodes > NODE_LIMIT) {
        truncated = true;
        return;
      }
      const r = n.role;
      if (!STD.has(r)) customUnmapped.add(r);
      roles[r] = (roles[r] || 0) + 1;
      const described = !!(n.alt && n.alt.trim()) && !isPlaceholderAlt(n.alt ?? "");
      if (r === "Figure") {
        figures++;
        if (!described) figuresNoAlt++;
      } else if (r === "Formula") {
        formulas++;
        if (!described) formulasNoAlt++;
      } else if (r === "Link") linkElements++;
      else if (r === "L") {
        lists++;
        if (!listOk(n)) listsBadStructure++;
      }
      const h = /^H([1-6])$/.exec(r);
      if (h) headings.push(+h[1]);
      else if (r === "H") headings.push(0);
      let t = table;
      if (r === "Table") {
        tables++;
        if (!tableOk(n)) tablesBadStructure++;
        t = { th: 0 };
      }
      if (r === "TH") {
        th++;
        if (!n.scope) thNoScope++;
        if (t) t.th++;
      }
      for (const c of n.children ?? []) if (!truncated) walk(c, t, fig || r === "Figure");
      if (r === "Table" && t && t.th === 0) tablesWithoutTH++;
    };

    const scan = Math.min(pdf.numPages, PAGE_SCAN_LIMIT);
    for (let i = 1; i <= scan; i++) {
      const page = await pdf.getPage(i);
      const tree = (await page.getStructTree().catch(() => null)) as TreeNode | null;
      if (tree) {
        // pdf.js gives a tree (perhaps empty) only when the file has a structure tree root.
        anyTree = true;
        if (!truncated) for (const c of tree.children ?? []) walk(c, null);
      }
      let ops: { fnArray: number[]; argsArray: unknown[] } | null = null;
      try {
        ops = await page.getOperatorList();
      } catch {
        unavailable.add("fonts");
      }
      if (ops && ops.fnArray.length) {
        pagesWithContent++;
        if (!tree) pagesNoTree++;
        for (let k = 0; k < ops.fnArray.length; k++) {
          if (ops.fnArray[k] !== fontOp) continue;
          const id = (ops.argsArray[k] as unknown[] | null)?.[0];
          if (typeof id !== "string" || fontSeen.has(id) || fonts >= FONT_LIMIT) continue;
          fontSeen.add(id);
          let f: Record<string, unknown> | null = null;
          try {
            f = page.commonObjs.has(id) ? (page.commonObjs.get(id) as Record<string, unknown>) : null;
          } catch {
            f = null;
          }
          if (!f || f.isType3Font) continue; // Type 3 glyphs are drawn inside the file
          fonts++;
          if (f.missingFile === true) {
            fontsNotEmbedded++;
            fontNamesNotEmbedded.add(String(f.name || "unnamed font").replace(/^[A-Z]{6}\+/, ""));
          }
        }
      }
      const annots = (await page.getAnnotations().catch(() => [])) as AnnotationData[];
      let real = 0;
      for (const a of annots) {
        if (a.subtype === "Popup") continue;
        real++;
        const tagged = typeof a.structParent === "number" && a.structParent >= 0;
        if (a.subtype === "Link") {
          linkAnnots++;
          if (!a.contentsObj?.str?.trim()) linkAnnotsNoContents++;
          if (!tagged) linkAnnotsUntagged++;
        } else if (a.subtype === "Widget") {
          widgets++;
          if (!tagged) widgetsUntagged++;
          if (!a.pushButton) {
            fields++;
            if (!a.alternativeText?.trim()) fieldsNoTU++;
          }
        }
      }
      if (real) pagesWithAnnots++;
      page.cleanup();
    }
    // pdf.js does not expose a page's /Tabs entry.
    if (pagesWithAnnots) unavailable.add("tabOrder");

    const marked = markGet("Marked");
    const hasRoot = anyTree;
    const titleRaw = String(info.Title ?? "");
    return {
      encrypted,
      accessibilityAllowed,
      marked,
      suspects: markGet("Suspects"),
      hasRoot,
      lang: String(info.Language ?? "").trim(),
      displayDocTitle,
      hasOutline: Array.isArray(outline) && outline.length > 0,
      hasXmp: !!md?.metadata,
      infoTitle: titleRaw.replace(/\u0000/g, "").trim(),
      roles,
      customUnmapped: [...customUnmapped],
      headings,
      figures,
      figuresNoAlt,
      formulas,
      formulasNoAlt,
      tables,
      tablesWithoutTH,
      tablesBadStructure,
      th,
      thNoScope,
      lists,
      listsBadStructure,
      linkElements,
      nodes: Math.min(nodes, NODE_LIMIT),
      truncated,
      pagesWithAnnots,
      // Unknown here; the tabOrder check is reported as not checked instead.
      pagesAnnotsNoTabs: 0,
      linkAnnots,
      linkAnnotsNoContents,
      linkAnnotsUntagged,
      widgets,
      widgetsUntagged,
      fields,
      fieldsNoTU,
      pagesWithContent,
      // A tagged page has a tree pdf.js can find from its /StructParents entry.
      pagesUntagged: hasRoot ? pagesNoTree : 0,
      structMcids,
      figureMcids,
      fonts,
      fontsNotEmbedded,
      fontNamesNotEmbedded: [...fontNamesNotEmbedded].slice(0, 6),
      pageCount: pdf.numPages,
      source: "pdf.js",
      unavailable: [...unavailable],
    };
  } finally {
    await task.destroy();
  }
}

/**
 * For an encrypted file that pdf-lib can open, pdf-lib reads the layout of the tags and pages
 * correctly but sees text strings still encrypted. Take those string answers (language, picture
 * and link descriptions, title) from pdf.js, which decrypts them.
 */
export function mergeEncrypted(lib: StructureFacts, js: StructureFacts): StructureFacts {
  const out: StructureFacts = {
    ...lib,
    lang: js.lang,
    infoTitle: js.infoTitle || lib.infoTitle,
    linkAnnotsNoContents: Math.min(js.linkAnnotsNoContents, lib.linkAnnots),
    source: "pdf-lib+pdf.js",
  };
  if (js.hasRoot) {
    out.figures = js.figures;
    out.figuresNoAlt = js.figuresNoAlt;
    out.formulas = js.formulas;
    out.formulasNoAlt = js.formulasNoAlt;
  }
  return out;
}
