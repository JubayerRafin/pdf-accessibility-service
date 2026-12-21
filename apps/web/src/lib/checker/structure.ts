import type { StructureFacts } from "./types";

import type { PDFDict as PDFDictT } from "pdf-lib";

// pdf-lib is passed in so the same code runs in the browser worker and in Node tests.
type PDFLibModule = typeof import("pdf-lib");
// pdf-lib's object classes have protected constructors, which defeats TypeScript's narrowing,
// so values read from the file are typed loosely and checked with instanceof at runtime.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Obj = any;

// Standard structure types of PDF 1.7 (ISO 32000-1), which PDF/UA-1 builds on. PDF 2.0 types
// such as Aside or Title are not standard there and must be role-mapped.
/** Alt text that only stands in for a description, such as an editor's "Description needed". */
const PLACEHOLDER_ALT =
  /^(description needed|alt text needed|add (a |an )?description|image|picture|photo|graphic|figure|img|untitled)\.?$/i;
export function isPlaceholderAlt(alt: string): boolean {
  return PLACEHOLDER_ALT.test(alt.trim());
}

export const STD = new Set(
  (
    "Document Part Art Sect Div BlockQuote Caption TOC TOCI Index NonStruct Private " +
    "P H H1 H2 H3 H4 H5 H6 L LI Lbl LBody Table TR TH TD THead TBody TFoot Span Quote Note Reference " +
    "BibEntry Code Link Annot Ruby RB RT RP Warichu WT WP Figure Formula Form"
  ).split(" "),
);
export const NODE_LIMIT = 200_000;
export const FONT_LIMIT = 2_000;

export function loadWithPdfLib(bytes: Uint8Array, PDFLib: PDFLibModule) {
  return PDFLib.PDFDocument.load(bytes, {
    ignoreEncryption: true,
    updateMetadata: false,
    throwOnInvalidObject: false,
  });
}

export async function structureFromPdfLib(
  bytes: Uint8Array,
  PDFLib: PDFLibModule,
  loaded?: import("pdf-lib").PDFDocument,
): Promise<StructureFacts> {
  const { PDFName, PDFDict, PDFArray, PDFRef, PDFNumber, PDFStream } = PDFLib;
  const doc = loaded ?? (await loadWithPdfLib(bytes, PDFLib));
  const ctx = doc.context;
  const cat = doc.catalog;
  const N = (s: string) => PDFName.of(s);
  const look = (o: unknown): Obj | undefined => {
    try {
      return o instanceof PDFRef ? ctx.lookup(o) : (o as Obj);
    } catch {
      return undefined;
    }
  };
  const get = (d: unknown, k: string): Obj | undefined =>
    d instanceof PDFDict ? look(d.get(N(k))) : undefined;
  const decode = (o: unknown): string => {
    if (!o) return "";
    const x = o as { decodeText?: () => string; asString?: () => string };
    try {
      if (typeof x.decodeText === "function") return x.decodeText();
    } catch {
      /* fall through */
    }
    try {
      return String(typeof x.asString === "function" ? x.asString() : o);
    } catch {
      return "";
    }
  };
  const nameOf = (o: unknown) => decode(o).replace(/^\//, "");
  const encrypted = !!doc.isEncrypted;

  // Security: bit 10 (value 512) of /P lets assistive technology extract content.
  let accessibilityAllowed = true;
  if (encrypted) {
    const enc = look((ctx.trailerInfo as { Encrypt?: unknown }).Encrypt);
    const p = get(enc, "P");
    const r = get(enc, "R");
    const pv = p instanceof PDFNumber ? p.asNumber() : -1;
    const rv = r instanceof PDFNumber ? r.asNumber() : 3;
    accessibilityAllowed = rv <= 2 ? (pv & 16) !== 0 : (pv & 512) !== 0;
  }

  const markInfo = get(cat, "MarkInfo");
  const marked = String(get(markInfo, "Marked")) === "true";
  const suspects = String(get(markInfo, "Suspects")) === "true";
  const root = get(cat, "StructTreeRoot");
  const hasRoot = root instanceof PDFDict;
  const langObj = get(cat, "Lang");
  const lang = langObj ? (encrypted ? "(protected)" : decode(langObj).trim()) : "";
  const vp = get(cat, "ViewerPreferences");
  const displayDocTitle = String(get(vp, "DisplayDocTitle")) === "true";
  const outlines = get(cat, "Outlines");
  const hasOutline = outlines instanceof PDFDict && !!outlines.get(N("First"));
  const hasXmp = get(cat, "Metadata") instanceof PDFStream;
  let infoTitle = "";
  try {
    infoTitle = encrypted ? "" : doc.getTitle() || "";
  } catch {
    /* ignore */
  }

  // Role map: custom tag names -> standard names
  const roleMap: Record<string, string> = {};
  const rm = get(root, "RoleMap");
  if (rm instanceof PDFDict) {
    for (const [k, v] of rm.entries()) {
      const t = look(v);
      if (t) roleMap[nameOf(k)] = nameOf(t);
    }
  }
  const toStd = (r: string) => {
    let x = r;
    let i = 0;
    while (!STD.has(x) && roleMap[x] && i++ < 10) x = roleMap[x];
    return x;
  };
  const roleOf = (d: unknown): string | null => {
    if (!(d instanceof PDFDict)) return null;
    const s = d.get(N("S"));
    return s ? toStd(nameOf(s)) : null;
  };
  /** Standard roles of the direct child elements of a structure element. */
  const childRoles = (d: PDFDictT): string[] => {
    const k = look(d.get(N("K")));
    const items = k instanceof PDFArray ? k.asArray() : k ? [k] : [];
    const out: string[] = [];
    for (const it of items) {
      const r = roleOf(look(it));
      if (r) out.push(r);
    }
    return out;
  };
  const children = (d: PDFDictT) => {
    const k = look(d.get(N("K")));
    const items = k instanceof PDFArray ? k.asArray() : k ? [k] : [];
    return items.map(look).filter((x): x is PDFDictT => roleOf(x) !== null);
  };
  const tableOk = (t: PDFDictT): boolean => {
    for (const c of children(t)) {
      const r = roleOf(c);
      if (r === "Caption") continue;
      if (r === "THead" || r === "TBody" || r === "TFoot") {
        if (!childRoles(c).every((x) => x === "TR")) return false;
        for (const tr of children(c))
          if (!childRoles(tr).every((x) => x === "TH" || x === "TD")) return false;
      } else if (r === "TR") {
        if (!childRoles(c).every((x) => x === "TH" || x === "TD")) return false;
      } else return false;
    }
    return children(t).length > 0;
  };
  const listOk = (l: PDFDictT): boolean => {
    const kids = children(l);
    if (!kids.length) return false;
    for (const c of kids) {
      const r = roleOf(c);
      if (r === "Caption" || r === "L") continue;
      if (r !== "LI") return false;
      if (!childRoles(c).every((x) => x === "Lbl" || x === "LBody")) return false;
    }
    return true;
  };
  const hasScope = (th: PDFDictT): boolean => {
    const a = look(th.get(N("A")));
    const attrs = a instanceof PDFArray ? a.asArray().map(look) : [a];
    return attrs.some((x) => x instanceof PDFDict && !!x.get(N("Scope")));
  };

  // Walk the structure tree in reading order.
  const roles: Record<string, number> = {};
  const customUnmapped = new Set<string>();
  const headings: number[] = [];
  const taggedObjs = new Set<string>();
  const structMcids = new Set<string>();
  // MCIDs inside a Figure (or its children): their text is replaced by the figure's alt text.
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
    truncated = false;
  if (hasRoot) {
    const seen = new Set<string>();
    type Item = {
      k?: unknown;
      table?: { th: number } | null;
      endTable?: { th: number };
      pg?: string;
      fig?: boolean;
    };
    const stack: Item[] = [{ k: (root as PDFDictT).get(N("K")), table: null }];
    while (stack.length) {
      const item = stack.pop()!;
      if (item.endTable) {
        if (item.endTable.th === 0) tablesWithoutTH++;
        continue;
      }
      let o: unknown = item.k;
      if (o instanceof PDFRef) {
        const key = o.toString();
        if (seen.has(key)) continue;
        seen.add(key);
        o = look(o);
      }
      if (!o) continue;
      if (o instanceof PDFNumber) {
        // An integer kid is an MCID on the element's page.
        if (item.pg && structMcids.size < 200_000) structMcids.add(`${item.pg}:${o.asNumber()}`);
        if (item.pg && item.fig && figureMcids.size < 200_000) figureMcids.add(`${item.pg}:${o.asNumber()}`);
        continue;
      }
      if (o instanceof PDFArray) {
        const arr = o.asArray();
        for (let i = arr.length - 1; i >= 0; i--)
          stack.push({ k: arr[i], table: item.table, pg: item.pg, fig: item.fig });
        continue;
      }
      if (!(o instanceof PDFDict)) continue;
      const pgRef = o.get(N("Pg"));
      const pg = pgRef instanceof PDFRef ? pgRef.toString() : item.pg;
      const S = o.get(N("S"));
      if (!S) {
        // Object reference (OBJR) to an annotation, or a marked-content reference (MCR).
        const ref = o.get(N("Obj"));
        if (ref instanceof PDFRef) taggedObjs.add(ref.toString());
        const mcid = o.get(N("MCID"));
        if (mcid instanceof PDFNumber && pg) {
          structMcids.add(`${pg}:${mcid.asNumber()}`);
          if (item.fig && figureMcids.size < 200_000) figureMcids.add(`${pg}:${mcid.asNumber()}`);
        }
        continue;
      }
      if (++nodes > NODE_LIMIT) {
        truncated = true;
        break;
      }
      const raw = nameOf(S);
      const std = toStd(raw);
      if (!STD.has(std)) customUnmapped.add(raw);
      roles[std] = (roles[std] || 0) + 1;
      const d = o;
      const hasText = (k: string) => {
        const v = get(d, k);
        return !!v && (encrypted || decode(v).trim().length > 0);
      };
      if (std === "Figure") {
        figures++;
        const alt = get(d, "Alt");
        const placeholder = !encrypted && isPlaceholderAlt(decode(alt));
        if ((!hasText("Alt") || placeholder) && !hasText("ActualText")) figuresNoAlt++;
      }
      if (std === "Formula") {
        formulas++;
        if (!hasText("Alt") && !hasText("ActualText")) formulasNoAlt++;
      }
      if (std === "Link") linkElements++;
      if (std === "L") {
        lists++;
        if (!listOk(d)) listsBadStructure++;
      }
      const m = /^H([1-6])$/.exec(std);
      if (m) headings.push(+m[1]);
      else if (std === "H") headings.push(0);
      let table = item.table ?? null;
      if (std === "Table") {
        tables++;
        if (!tableOk(d)) tablesBadStructure++;
        table = { th: 0 };
        stack.push({ endTable: table });
      }
      if (std === "TH") {
        th++;
        if (!hasScope(d)) thNoScope++;
        if (table) table.th++;
      }
      // Text under a Figure is not read, unless the figure gives it back as ActualText.
      const fig = item.fig || (std === "Figure" && !hasText("ActualText"));
      stack.push({ k: d.get(N("K")), table, pg, fig });
    }
  }

  // Pages: annotations, tab order, tagged content
  let pagesWithAnnots = 0,
    pagesAnnotsNoTabs = 0,
    linkAnnots = 0,
    linkAnnotsNoContents = 0,
    linkAnnotsUntagged = 0,
    widgets = 0,
    widgetsUntagged = 0,
    pagesWithContent = 0,
    pagesUntagged = 0;
  const pages = doc.getPages();
  const fontSeen = new Set<string>();
  const fontNamesNotEmbedded = new Set<string>();
  let fonts = 0,
    fontsNotEmbedded = 0;

  const checkFont = (ref: unknown) => {
    const key = ref instanceof PDFRef ? ref.toString() : "";
    if (key) {
      if (fontSeen.has(key)) return;
      fontSeen.add(key);
    }
    const f = look(ref);
    if (!(f instanceof PDFDict) || fonts >= FONT_LIMIT) return;
    const sub = nameOf(f.get(N("Subtype")));
    if (sub === "Type3") return; // glyphs are drawn inside the file
    let desc = get(f, "FontDescriptor");
    if (sub === "Type0") {
      const dfs = get(f, "DescendantFonts");
      const df = dfs instanceof PDFArray ? look(dfs.get(0)) : undefined;
      desc = get(df, "FontDescriptor");
    }
    fonts++;
    const embedded =
      desc instanceof PDFDict &&
      (!!desc.get(N("FontFile")) || !!desc.get(N("FontFile2")) || !!desc.get(N("FontFile3")));
    if (!embedded) {
      fontsNotEmbedded++;
      fontNamesNotEmbedded.add(nameOf(f.get(N("BaseFont"))) || "unnamed font");
    }
  };
  const fontsIn = (res: unknown, depth: number) => {
    const fdict = get(res, "Font");
    if (fdict instanceof PDFDict) for (const [, v] of fdict.entries()) checkFont(v);
    if (depth > 0) {
      const xo = get(res, "XObject");
      if (xo instanceof PDFDict)
        for (const [, v] of xo.entries()) {
          const x = look(v);
          if (x instanceof PDFStream && nameOf(x.dict.get(N("Subtype"))) === "Form")
            fontsIn(look(x.dict.get(N("Resources"))), depth - 1);
        }
    }
  };

  for (const p of pages) {
    const node = p.node;
    const contents = look(node.get(N("Contents")));
    const hasContent = contents instanceof PDFStream || (contents instanceof PDFArray && contents.size() > 0);
    if (hasContent) {
      pagesWithContent++;
      if (hasRoot && node.get(N("StructParents")) === undefined) pagesUntagged++;
    }
    fontsIn(look(node.get(N("Resources"))), 2);

    const annots = look(node.get(N("Annots")));
    if (!(annots instanceof PDFArray)) continue;
    let real = 0;
    for (const r of annots.asArray()) {
      const a = look(r);
      if (!(a instanceof PDFDict)) continue;
      const sub = nameOf(a.get(N("Subtype")));
      if (sub === "Popup") continue;
      real++;
      const tagged =
        (r instanceof PDFRef && taggedObjs.has(r.toString())) || a.get(N("StructParent")) !== undefined;
      if (sub === "Link") {
        linkAnnots++;
        if (!decode(look(a.get(N("Contents")))).trim()) linkAnnotsNoContents++;
        if (!tagged) linkAnnotsUntagged++;
      } else if (sub === "Widget") {
        widgets++;
        if (!tagged) widgetsUntagged++;
      }
    }
    if (!real) continue;
    pagesWithAnnots++;
    if (nameOf(look(node.get(N("Tabs")))) !== "S") pagesAnnotsNoTabs++;
  }

  // Form fields (raw walk, independent of pdf-lib's form helpers)
  let fields = 0,
    fieldsNoTU = 0;
  const acro = get(cat, "AcroForm");
  const fseen = new Set<string>();
  const walkField = (ref: unknown, inheritedTU: boolean, depth: number) => {
    if (depth > 20) return;
    if (ref instanceof PDFRef) {
      const k = ref.toString();
      if (fseen.has(k)) return;
      fseen.add(k);
    }
    const f = look(ref);
    if (!(f instanceof PDFDict)) return;
    const tu = !!get(f, "TU") || inheritedTU;
    const kids = get(f, "Kids");
    const kidFields =
      kids instanceof PDFArray
        ? kids.asArray().filter((k) => {
            const d = look(k);
            return d instanceof PDFDict && (d.get(N("T")) || d.get(N("Kids")));
          })
        : [];
    if (kidFields.length) {
      kidFields.forEach((k) => walkField(k, tu, depth + 1));
      return;
    }
    if (nameOf(get(f, "FT")) === "Btn") {
      const ff = get(f, "Ff");
      const flags = ff instanceof PDFNumber ? ff.asNumber() : 0;
      if (flags & (1 << 16)) return; // push buttons have no value to describe
    }
    fields++;
    if (!tu) fieldsNoTU++;
  };
  const flist = get(acro, "Fields");
  if (flist instanceof PDFArray) flist.asArray().forEach((r) => walkField(r, false, 0));

  return {
    encrypted,
    accessibilityAllowed,
    marked,
    suspects,
    hasRoot,
    lang,
    displayDocTitle,
    hasOutline,
    hasXmp,
    infoTitle,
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
    nodes,
    truncated,
    pagesWithAnnots,
    pagesAnnotsNoTabs,
    linkAnnots,
    linkAnnotsNoContents,
    linkAnnotsUntagged,
    widgets,
    widgetsUntagged,
    fields,
    fieldsNoTU,
    pagesWithContent,
    pagesUntagged,
    structMcids,
    figureMcids,
    fonts,
    fontsNotEmbedded,
    fontNamesNotEmbedded: [...fontNamesNotEmbedded].slice(0, 6),
    pageCount: pages.length,
    source: "pdf-lib",
    unavailable: [],
  };
}
