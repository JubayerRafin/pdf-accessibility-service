/**
 * Run the browser checker (same code, in Node) on PDF files given on the command line and print one JSON
 * object per file: score, grade and each check's status.
 * Usage: pnpm --filter web exec tsx scripts/check-files.ts a.pdf b.pdf > out.json
 */
import { readFileSync } from "node:fs";
import { basename, join, resolve } from "node:path";

import * as PDFLib from "pdf-lib";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";

import { analyzePdf, isError } from "../src/lib/checker";

const PDFJS = resolve(import.meta.dirname, "../node_modules/pdfjs-dist");
const out: Record<string, unknown>[] = [];
for (const arg of process.argv.slice(2).filter((a) => a !== "--")) {
  const bytes = new Uint8Array(readFileSync(resolve(arg)));
  const r = await analyzePdf(bytes, {
    pdfjs: pdfjs as unknown as typeof import("pdfjs-dist"),
    PDFLib,
    cMapUrl: join(PDFJS, "cmaps") + "/",
    standardFontDataUrl: join(PDFJS, "standard_fonts") + "/",
    wasmUrl: join(PDFJS, "wasm") + "/",
  });
  if (isError(r)) out.push({ file: basename(arg), error: r.error });
  else
    out.push({
      file: basename(arg),
      score: r.score,
      grade: r.grade,
      coverage: r.coverage,
      source: r.structSource,
      pages: r.pages,
      checks: Object.fromEntries(r.checks.map((c) => [c.id, c.status])),
    });
}
process.stdout.write(JSON.stringify(out, null, 1) + "\n");
