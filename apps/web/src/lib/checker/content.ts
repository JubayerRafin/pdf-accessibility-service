import type { ContentFacts, Progress } from "./types";

type PdfjsModule = typeof import("pdfjs-dist");

export const PAGE_SCAN_LIMIT = 150;

/** "p12R_mc3" (gen 0) or "p12R1_mc3" (gen 1) -> "12 0 R:3", the key the content scan uses. */
export function mcidKey(id: string): string | null {
  const m = /^p(\d+)R(\d*)_mc(\d+)$/.exec(id);
  return m ? `${m[1]} ${m[2] || "0"} R:${m[3]}` : null;
}

const IMAGE_OPS = [
  "paintImageXObject",
  "paintInlineImageXObject",
  "paintImageMaskXObject",
  "paintImageXObjectRepeat",
  "paintInlineImageXObjectGroup",
  "paintImageMaskXObjectGroup",
  "paintImageMaskXObjectRepeat",
  "paintJpegXObject",
  "paintSolidColorImageMask",
];
const DRAW_OPS = [
  "showText",
  "showSpacedText",
  "nextLineShowText",
  "nextLineSetSpacingShowText",
  "shadingFill",
  "fill",
  "eoFill",
  "stroke",
  "fillStroke",
  "eoFillStroke",
  "closeStroke",
  "closeFillStroke",
  "closeEOFillStroke",
  "paintFormXObjectBegin",
];

function cleanTitle(raw: string): string {
  let title = raw;
  // Undecoded UTF-16BE, seen with some producers.
  if (title.charCodeAt(0) === 0xfe && title.charCodeAt(1) === 0xff) {
    let t = "";
    for (let i = 2; i + 1 < title.length; i += 2)
      t += String.fromCharCode((title.charCodeAt(i) << 8) | title.charCodeAt(i + 1));
    title = t;
  }
  return title.replace(/\u0000/g, "").trim();
}

export interface PdfjsOptions {
  /** Folder with pdf.js character maps, needed to read text in many CJK fonts. */
  cMapUrl?: string;
  standardFontDataUrl?: string;
  /** Folder with pdf.js WebAssembly image decoders (JPEG 2000, JBIG2). */
  wasmUrl?: string;
  /** Let pdf.js fetch those assets itself. Needed inside a Web Worker, which has no document. */
  useWorkerFetch?: boolean;
}

export async function contentFromPdfjs(
  bytes: Uint8Array,
  pdfjs: PdfjsModule,
  onProgress?: Progress,
  opts: PdfjsOptions = {},
): Promise<ContentFacts> {
  const task = pdfjs.getDocument({
    data: bytes,
    cMapUrl: opts.cMapUrl,
    cMapPacked: true,
    standardFontDataUrl: opts.standardFontDataUrl,
    wasmUrl: opts.wasmUrl,
    ...(opts.useWorkerFetch !== undefined ? { useWorkerFetch: opts.useWorkerFetch } : {}),
    disableFontFace: true,
    useSystemFonts: false,
    stopAtErrors: false,
    verbosity: 0,
  });
  const pdf = await task.promise;
  const ops = pdfjs.OPS as unknown as Record<string, number>;
  const imgOps = new Set(IMAGE_OPS.map((n) => ops[n]).filter((v) => v !== undefined));
  const drawOps = new Set([...IMAGE_OPS, ...DRAW_OPS].map((n) => ops[n]).filter((v) => v !== undefined));
  drawOps.delete(ops.paintFormXObjectBegin); // a form only draws through the ops inside it
  const BEGIN = new Set([ops.beginMarkedContent, ops.beginMarkedContentProps]);
  const END = ops.endMarkedContent;
  const PATH = ops.constructPath;
  const END_PATH = ops.endPath;
  let title = "",
    xmpTitle = "",
    pdfua = "",
    producer = "";
  let marked: boolean | null = null;
  try {
    const md = await pdf.getMetadata();
    const info = (md.info ?? {}) as Record<string, unknown>;
    xmpTitle = cleanTitle(String(md.metadata?.get("dc:title") ?? ""));
    title = xmpTitle || cleanTitle(String(info.Title ?? ""));
    pdfua = String(md.metadata?.get("pdfuaid:part") ?? "");
    producer = String(info.Producer ?? "").slice(0, 120);
  } catch {
    /* no metadata */
  }
  try {
    const mi = (await pdf.getMarkInfo()) as unknown;
    if (mi instanceof Map) marked = !!mi.get("Marked");
    else if (mi && typeof mi === "object") marked = !!(mi as { Marked?: boolean }).Marked;
  } catch {
    /* older files */
  }
  const total = pdf.numPages;
  const scanCount = Math.min(total, PAGE_SCAN_LIMIT);
  let chars = 0,
    badChars = 0,
    imagePages = 0,
    imageOnlyPages = 0,
    emptyPages = 0,
    images = 0,
    unmarkedPages = 0;
  const imageOnlyList: number[] = [];
  const unmarkedList: number[] = [];
  const mcidsByPage: Record<string, number[]> = {};
  const textByMcid: Record<string, number> = {};
  let textKeys = 0;
  for (let i = 1; i <= scanCount; i++) {
    const page = await pdf.getPage(i);
    const tc = await page.getTextContent({ includeMarkedContent: true });
    let c = 0;
    // Which tagged sequence each piece of text sits in, so the checks can see text hidden
    // inside a Figure (a screen reader reads the figure's alt text instead).
    const open: (string | null)[] = [];
    for (const it of tc.items) {
      if ("type" in it) {
        if (it.type === "beginMarkedContentProps" || it.type === "beginMarkedContent") {
          const key = it.type === "beginMarkedContentProps" && it.id ? mcidKey(it.id) : null;
          open.push(key ?? (open.length ? open[open.length - 1] : null));
        } else if (it.type === "endMarkedContent") open.pop();
        continue;
      }
      const s = it.str.replace(/\s+/g, "");
      c += s.length;
      const at = open.length ? open[open.length - 1] : null;
      if (at && s.length && textKeys < 50_000) {
        if (!(at in textByMcid)) textKeys++;
        textByMcid[at] = (textByMcid[at] ?? 0) + s.length;
      }
      for (const ch of s) {
        const cp = ch.codePointAt(0)!;
        // Symbol-font bullets (U+F020-F0FF) are common and harmless; other private-use or
        // replacement characters are not.
        if ((cp >= 0xe000 && cp <= 0xf8ff && !(cp >= 0xf020 && cp <= 0xf0ff)) || cp === 0xfffd || cp < 0x20)
          badChars++;
      }
    }
    chars += c;
    const list = await page.getOperatorList();
    let pi = 0,
      unmarked = 0;
    // Content drawn outside a tagged sequence (one with an MCID) or an Artifact sequence is
    // neither tagged nor decoration (PDF/UA 7.1-3). Other sequences, such as optional
    // content, inherit from the one around them. Paths that only clip (end with "n") draw
    // nothing.
    const covered: boolean[] = [];
    const pageMcids: number[] = [];
    const isCovered = () => (covered.length ? covered[covered.length - 1] : false);
    for (let k = 0; k < list.fnArray.length; k++) {
      const fn = list.fnArray[k];
      const args = list.argsArray[k] as unknown[] | null;
      if (imgOps.has(fn)) pi++;
      if (BEGIN.has(fn)) {
        const tag = typeof args?.[0] === "string" ? args[0] : (args?.[0] as { name?: string })?.name;
        const tagged = fn === ops.beginMarkedContentProps && typeof args?.[1] === "number";
        if (tagged && pageMcids.length < 5000) pageMcids.push(args![1] as number);
        covered.push(isCovered() || tag === "Artifact" || tagged);
      } else if (fn === END) covered.pop();
      else if (!isCovered()) {
        if (drawOps.has(fn)) unmarked++;
        else if (fn === PATH && (!args || args[0] !== END_PATH)) unmarked++;
      }
    }
    const ref = (page as unknown as { ref?: { num: number; gen: number } }).ref;
    if (ref && pageMcids.length) mcidsByPage[`${ref.num} ${ref.gen} R`] = pageMcids;
    if (unmarked) {
      unmarkedPages++;
      if (unmarkedList.length < 12) unmarkedList.push(i);
    }
    images += pi;
    if (pi) imagePages++;
    if (c < 20 && pi) {
      imageOnlyPages++;
      if (imageOnlyList.length < 12) imageOnlyList.push(i);
    }
    if (c < 20 && !pi) emptyPages++;
    page.cleanup();
    if (onProgress) await onProgress(i, scanCount, "pages");
  }
  await task.destroy();
  return {
    title,
    xmpTitle,
    pdfua,
    producer,
    marked,
    total,
    scanCount,
    chars,
    badChars,
    imagePages,
    imageOnlyPages,
    imageOnlyList,
    emptyPages,
    images,
    unmarkedPages,
    unmarkedList,
    mcidsByPage,
    textByMcid,
  };
}
