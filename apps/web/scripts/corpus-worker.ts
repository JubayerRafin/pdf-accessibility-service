/** Worker for check-corpus.ts: checks one file per message so a stuck file can be timed out. */
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { parentPort } from "node:worker_threads";

import * as PDFLib from "pdf-lib";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";

import { analyzePdf, isError } from "../src/lib/checker";

const PDFJS = resolve(import.meta.dirname, "../node_modules/pdfjs-dist");

parentPort!.on("message", async (msg: { path: string; reader?: "auto" | "pdf.js" }) => {
  const t0 = performance.now();
  try {
    const bytes = new Uint8Array(readFileSync(msg.path));
    const r = await analyzePdf(bytes, {
      pdfjs: pdfjs as unknown as typeof import("pdfjs-dist"),
      PDFLib,
      cMapUrl: join(PDFJS, "cmaps") + "/",
      standardFontDataUrl: join(PDFJS, "standard_fonts") + "/",
      wasmUrl: join(PDFJS, "wasm") + "/",
      structureReader: msg.reader ?? "auto",
    });
    const ms = Math.round(performance.now() - t0);
    if (isError(r)) parentPort!.postMessage({ error: r.error, debug: r.debug ?? "", ms });
    else {
      const rr = r as typeof r & { coverage?: number; structSource?: string };
      parentPort!.postMessage({
        score: rr.score,
        coverage: rr.coverage,
        reader: rr.structSource,
        unknown: rr.checks.filter((c) => c.status === "unknown").map((c) => c.id),
        checks: Object.fromEntries(rr.checks.map((c) => [c.id, c.status])),
        structError: rr.structError,
        ms,
      });
    }
  } catch (e) {
    parentPort!.postMessage({ crash: String((e as Error)?.stack ?? e).slice(0, 400), ms: 0 });
  }
});
