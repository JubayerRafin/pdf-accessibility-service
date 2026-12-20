import { buildChecks, score } from "./checks";
import { contentFromPdfjs } from "./content";
import { structureFromPdfLib } from "./structure";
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
      message: "This file could not be opened as a PDF. It may be damaged or not a PDF.",
      debug: String((e as Error)?.message ?? e).slice(0, 300),
    };
  }
  let struct: StructureFacts | null = null;
  let structError = "";
  try {
    await libs.onProgress?.(0, 1, "structure");
    struct = await structureFromPdfLib(bytes.slice(), libs.PDFLib);
  } catch (e) {
    structError = String((e as Error)?.message ?? e).slice(0, 200);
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
    checks,
    score: sc.pct,
    grade: sc.grade,
    counts,
    ms: Math.round(now() - t0),
  };
}

export function isError(r: Report | ReportError): r is ReportError {
  return "error" in r;
}
