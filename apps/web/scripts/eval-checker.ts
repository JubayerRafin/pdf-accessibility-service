/**
 * Run the browser checker (same code, in Node) on every evaluation file listed in
 * eval/results/baseline.json and write eval/results/checker.json.
 * Usage: pnpm eval:checker [--small] [--reader pdf.js]
 * --reader pdf.js measures the backup structure reader alone and writes checker-pdfjs.json.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";

import * as PDFLib from "pdf-lib";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";

import { analyzePdf, isError } from "../src/lib/checker";

const ROOT = resolve(import.meta.dirname, "../../..");
const PDFJS = resolve(import.meta.dirname, "../node_modules/pdfjs-dist");
const small = process.argv.includes("--small"); // pnpm passes "--" through, which is fine
const pdfjsOnly = process.argv.includes("pdf.js");
const baselinePath = join(ROOT, "eval/results", small ? "baseline-small.json" : "baseline.json");
const baseline = JSON.parse(readFileSync(baselinePath, "utf8")) as {
  files: { id: string; path: string; split: string; source: string }[];
};

const out: Record<string, unknown>[] = [];
const t0 = performance.now();
for (const f of baseline.files) {
  const p = f.path.startsWith("/") ? f.path : join(ROOT, f.path);
  const bytes = new Uint8Array(readFileSync(p));
  const s = performance.now();
  let r;
  try {
    r = await analyzePdf(bytes, {
      pdfjs: pdfjs as unknown as typeof import("pdfjs-dist"),
      PDFLib,
      cMapUrl: join(PDFJS, "cmaps") + "/",
      standardFontDataUrl: join(PDFJS, "standard_fonts") + "/",
      wasmUrl: join(PDFJS, "wasm") + "/",
      structureReader: pdfjsOnly ? "pdf.js" : "auto",
    });
  } catch (e) {
    r = { error: "crash", message: String(e).slice(0, 200) };
  }
  const ms = Math.round(performance.now() - s);
  if ("error" in r || isError(r)) out.push({ id: f.id, error: r.error, ms });
  else
    out.push({
      id: f.id,
      score: r.score,
      coverage: r.coverage,
      source: r.structSource,
      pages: r.pages,
      ms,
      checks: Object.fromEntries(r.checks.map((c) => [c.id, c.status])),
    });
  if (out.length % 50 === 0) console.error(`${out.length}/${baseline.files.length}`);
}
const total = Math.round(performance.now() - t0);
writeFileSync(
  join(ROOT, "eval/results", `checker${pdfjsOnly ? "-pdfjs" : ""}${small ? "-small" : ""}.json`),
  JSON.stringify(
    { generated_at: new Date().toISOString().slice(0, 19) + "Z", total_ms: total, files: out },
    null,
    1,
  ),
);
console.error(`checked ${out.length} files in ${(total / 1000).toFixed(1)} s`);
