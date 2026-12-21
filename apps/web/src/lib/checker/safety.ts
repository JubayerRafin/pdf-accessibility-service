/* Cheap checks before pdf.js reads the pages, the same idea as the engine's intake (engine
   src/a11y_engine/pdf/safety.py): a small file can be built to inflate to gigabytes, and pdf.js
   would try to hold all of it, freezing or crashing the visitor's tab. These checks read the file's
   own numbers (page and picture sizes) and count how far each page's drawing instructions inflate,
   chunk by chunk, without keeping them. Limits are lower than the engine's: this runs on a phone. */

type PDFLibModule = typeof import("pdf-lib");
type PDFDocument = import("pdf-lib").PDFDocument;

export const LIMITS = {
  maxPageSidePt: 14400, // 200 inches, the largest page the format defines
  maxContentMbPerPage: 48,
  maxContentMbTotal: 256,
  maxImageMb: 512, // one picture once opened
  maxPagesScanned: 500,
};

const MB = 1024 * 1024;

/** Bytes a Flate stream inflates to, stopping just past `cap`. null: not measured here. */
export async function inflatedSize(raw: Uint8Array, cap: number): Promise<number | null> {
  if (typeof DecompressionStream === "undefined") return null;
  const stream = new Blob([raw as BlobPart]).stream().pipeThrough(new DecompressionStream("deflate"));
  const reader = stream.getReader();
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > cap) {
        await reader.cancel();
        break;
      }
    }
  } catch {
    // damaged data: what came out is what any reader gets
  }
  return total;
}

/** A plain reason when the file is past a limit, or "" when it is fine to read. */
export async function safetyProblem(doc: PDFDocument, PDFLib: PDFLibModule): Promise<string> {
  const { PDFName, PDFDict, PDFArray, PDFRef, PDFNumber, PDFRawStream } = PDFLib;
  const ctx = doc.context;
  const N = (s: string) => PDFName.of(s);
  const look = (o: unknown): unknown => {
    try {
      return o instanceof PDFRef ? ctx.lookup(o) : o;
    } catch {
      return undefined;
    }
  };
  const num = (o: unknown, d = 0): number => {
    const v = look(o);
    return v instanceof PDFNumber ? v.asNumber() : d;
  };
  const sizes = new Map<unknown, number>();
  let total = 0;

  const streamSize = async (s: unknown, cap: number): Promise<number> => {
    if (sizes.has(s)) return sizes.get(s)!;
    let size = 0;
    if (s instanceof PDFRawStream) {
      const f = look(s.dict.get(N("Filter")));
      const filters = f instanceof PDFArray ? f.asArray().map((x) => String(look(x))) : f ? [String(f)] : [];
      if (filters.length === 0) size = s.contents.byteLength;
      else if (filters.length === 1 && (filters[0] === "/FlateDecode" || filters[0] === "/Fl"))
        size = (await inflatedSize(s.contents, cap)) ?? 0;
    }
    sizes.set(s, size);
    total += size;
    return size;
  };

  const imageMb = (d: import("pdf-lib").PDFDict): number => {
    const w = num(d.get(N("Width"))),
      h = num(d.get(N("Height")));
    if (String(look(d.get(N("ImageMask")))) === "true") return (w * h) / 8 / MB;
    const bpc = Math.min(16, Math.max(1, num(d.get(N("BitsPerComponent")), 8)));
    const cs = look(d.get(N("ColorSpace")));
    let n = 3;
    const name = cs instanceof PDFArray ? String(look(cs.get(0))) : cs ? String(cs) : "";
    if (/Gray|Indexed|Separation|Pattern/.test(name)) n = 1;
    else if (/CMYK/.test(name)) n = 4;
    else if (name === "/ICCBased" && cs instanceof PDFArray) {
      const prof = look(cs.get(1));
      const dict = prof instanceof PDFRawStream ? prof.dict : prof instanceof PDFDict ? prof : null;
      n = dict ? num(dict.get(N("N")), 3) : 3;
    }
    return (w * h * Math.max(1, n) * bpc) / 8 / MB;
  };

  const seenImages = new Set<unknown>();
  const forms = async (
    res: unknown,
    depth: number,
    path: Set<unknown>,
    cap: number,
  ): Promise<number | string> => {
    const r = look(res);
    if (depth > 12 || !(r instanceof PDFDict)) return 0;
    const xo = look(r.get(N("XObject")));
    if (!(xo instanceof PDFDict)) return 0;
    let sum = 0;
    for (const [, ref] of xo.entries().slice(0, 5000)) {
      const s = look(ref);
      if (!(s instanceof PDFRawStream)) continue;
      const sub = String(look(s.dict.get(N("Subtype"))));
      if (sub === "/Image") {
        if (seenImages.has(s)) continue;
        seenImages.add(s);
        const mb = imageMb(s.dict);
        if (mb > LIMITS.maxImageMb)
          return `a picture in it takes ${Math.round(mb).toLocaleString("en")} MB once opened`;
      } else if (sub === "/Form" && !path.has(s)) {
        sum += await streamSize(s, cap);
        if (sum > cap) return sum;
        const inner = await forms(s.dict.get(N("Resources")), depth + 1, new Set([...path, s]), cap);
        if (typeof inner === "string") return inner;
        sum += inner;
      }
    }
    return sum;
  };

  const pages = doc.getPages().slice(0, LIMITS.maxPagesScanned);
  const cap = LIMITS.maxContentMbPerPage * MB;
  for (let i = 0; i < pages.length; i++) {
    const page = pages[i]!;
    const node = page.node;
    let side = 0;
    try {
      const { width, height } = page.getMediaBox();
      const unit = num(node.get(N("UserUnit")), 1) || 1;
      side = Math.max(Math.abs(width), Math.abs(height)) * unit;
    } catch {
      side = 0;
    }
    if (side > LIMITS.maxPageSidePt)
      return `page ${i + 1} is ${Math.round(side / 72).toLocaleString("en")} inches wide or tall`;
    const contents = look(node.get(N("Contents")));
    const streams = contents instanceof PDFArray ? contents.asArray().map(look) : [contents];
    let sum = 0;
    for (const s of streams) {
      sum += await streamSize(s, cap);
      if (sum > cap) break;
    }
    if (sum <= cap) {
      const f = await forms(node.get(N("Resources")), 0, new Set(), cap);
      if (typeof f === "string") return f;
      sum += f;
    }
    if (sum > cap)
      return `page ${i + 1} has more than ${LIMITS.maxContentMbPerPage} MB of drawing instructions`;
    if (total > LIMITS.maxContentMbTotal * MB)
      return `it has more than ${LIMITS.maxContentMbTotal} MB of drawing instructions`;
  }
  return "";
}

export function tooComplexMessage(reason: string): string {
  return (
    `This file is too heavy to check safely on this device: ${reason}. ` +
    "Reading it could freeze this tab, so the checker stopped before opening the pages."
  );
}
