import { buildChecks, score } from "./checks";
import { contentFromPdfjs } from "./content";
import { safetyProblem, tooComplexMessage } from "./safety";
import { loadWithPdfLib, structureFromPdfLib } from "./structure";
import { mergeEncrypted, structureFromPdfjs } from "./structure-pdfjs";
import type { Progress, Report, ReportError, Status, StructureFacts } from "./types";

export interface Libraries {
  pdfjs: typeof import("pdfjs-dist");
  PDFLib: typeof import("pdf-lib");
  onProgress?: Progress;
  now?: () => number;
  cMapUrl?: string;
  standardFontDataUrl?: string;
  wasmUrl?: string;
  useWorkerFetch?: boolean;
  /** Evaluation only: skip pdf-lib to measure the pdf.js backup reader on its own. */
  structureReader?: "auto" | "pdf.js";
}

export const MAX_BYTES = 100 * 1024 * 1024;

/** Check one PDF. Both libraries parse the file in memory; nothing leaves the device. */
export async function analyzePdf(bytes: Uint8Array, libs: Libraries): Promise<Report | ReportError> {
  const now = libs.now ?? (() => Date.now());
  const t0 = now();
  if (bytes.byteLength > MAX_BYTES)
    return {
      error: "too_large",
      message: "This file is larger than 100 MB, which is more than the checker can open on this device.",
    };
  // pdf-lib parses the file without inflating any page, so it goes first: the safety checks
  // run on it before pdf.js reads (and inflates) the pages, and the structure reader reuses it.
  let doc: import("pdf-lib").PDFDocument | null = null;
  let structError = "";
  if (libs.structureReader !== "pdf.js") {
    try {
      doc = await loadWithPdfLib(bytes.slice(), libs.PDFLib);
    } catch (e) {
      structError = String((e as Error)?.message ?? e).slice(0, 200);
    }
  }
  if (doc) {
    let problem = "";
    try {
      problem = await safetyProblem(doc, libs.PDFLib);
    } catch {
      problem = ""; // a page tree pdf-lib can't walk: pdf.js decides below
    }
    if (problem) return { error: "too_complex", message: tooComplexMessage(problem) };
  }
  let content;
  try {
    content = await contentFromPdfjs(bytes.slice(), libs.pdfjs, libs.onProgress, {
      cMapUrl: libs.cMapUrl,
      standardFontDataUrl: libs.standardFontDataUrl,
      wasmUrl: libs.wasmUrl,
      useWorkerFetch: libs.useWorkerFetch,
    });
  } catch (e) {
    const name = (e as { name?: string })?.name;
    if (name === "PasswordException")
      return {
        error: "password",
        message:
          "This PDF needs a password to open. A screen reader can't open it either until the password is removed.",
      };
    return {
      error: "unreadable",
      message: unreadableMessage(bytes),
      debug: String((e as Error)?.message ?? e).slice(0, 300),
    };
  }
  // Structure: pdf-lib first (it sees every page's settings), pdf.js as the backup. pdf.js
  // opened this file already, so the backup can read anything pdf-lib can't: encrypted files,
  // compressed object streams, damaged cross-reference tables.
  const pdfjsOpts = {
    cMapUrl: libs.cMapUrl,
    wasmUrl: libs.wasmUrl,
    useWorkerFetch: libs.useWorkerFetch,
  };
  let struct: StructureFacts | null = null;
  await libs.onProgress?.(0, 1, "structure");
  if (doc) {
    try {
      struct = await structureFromPdfLib(bytes, libs.PDFLib, doc);
    } catch (e) {
      structError = String((e as Error)?.message ?? e).slice(0, 200);
    }
  }
  if (!struct || struct.encrypted) {
    try {
      const js = await structureFromPdfjs(bytes.slice(), libs.pdfjs, pdfjsOpts);
      struct = struct ? mergeEncrypted(struct, js) : js;
    } catch (e) {
      structError += (structError ? " | " : "") + String((e as Error)?.message ?? e).slice(0, 200);
    }
  }
  const checks = buildChecks(struct, content);
  const sc = score(checks);
  const counts: Record<Status, number> = { pass: 0, warn: 0, fail: 0, na: 0, unknown: 0 };
  for (const c of checks) counts[c.status]++;
  return {
    pages: content.total,
    scanned: content.scanCount,
    images: content.images,
    producer: content.producer,
    encrypted: !!struct?.encrypted,
    structError,
    structSource: struct?.source ?? "none",
    checks,
    score: sc.pct,
    grade: sc.grade,
    coverage: sc.coverage,
    counts,
    ms: Math.round(now() - t0),
  };
}

/** Say what kind of broken file this looks like, so the person knows what to try next. */
export function unreadableMessage(bytes: Uint8Array): string {
  const head = new TextDecoder("latin1").decode(bytes.subarray(0, 1024));
  if (!head.includes("%PDF-"))
    return "This file is not a PDF, even if its name ends in .pdf. Export or save it as a PDF and check that copy.";
  const tail = new TextDecoder("latin1").decode(bytes.subarray(Math.max(0, bytes.length - 2048)));
  if (!tail.includes("%%EOF"))
    return "This PDF looks incomplete: its end is missing, as happens when a download or copy stops early. Download or export it again and check the new copy.";
  return "This PDF is damaged in a way that stops it from opening. If it opens in a PDF viewer, use Save As there to make a fresh copy and check that copy.";
}

export function isError(r: Report | ReportError): r is ReportError {
  return "error" in r;
}
