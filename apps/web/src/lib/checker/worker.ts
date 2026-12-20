/// <reference lib="webworker" />
/* Web Worker: parses the PDF off the main thread so the page stays responsive.
   pdf.js runs in "fake worker" mode inside this worker (no nested worker needed). */
import type { Report, ReportError } from "./types";

export type WorkerIn = { type: "check"; bytes: ArrayBuffer; base: string };
export type WorkerOut =
  | { type: "progress"; done: number; total: number; phase: "pages" | "structure" }
  | { type: "result"; result: Report | ReportError };

const ctx = self as unknown as DedicatedWorkerGlobalScope;

ctx.onmessage = async (e: MessageEvent<WorkerIn>) => {
  if (e.data.type !== "check") return;
  const [pdfjs, PDFLib, workerModule, { analyzePdf }] = await Promise.all([
    import("pdfjs-dist"),
    import("pdf-lib"),
    import("pdfjs-dist/build/pdf.worker.min.mjs"),
    import("./analyze"),
  ]);
  (globalThis as unknown as { pdfjsWorker: unknown }).pdfjsWorker = workerModule;
  let last = 0;
  const result = await analyzePdf(new Uint8Array(e.data.bytes), {
    pdfjs,
    PDFLib,
    cMapUrl: `${e.data.base}/pdfjs/cmaps/`,
    standardFontDataUrl: `${e.data.base}/pdfjs/standard_fonts/`,
    wasmUrl: `${e.data.base}/pdfjs/wasm/`,
    useWorkerFetch: true,
    onProgress: (done, total, phase) => {
      const now = performance.now();
      if (phase === "structure" || done === total || now - last > 120) {
        last = now;
        ctx.postMessage({ type: "progress", done, total, phase } satisfies WorkerOut);
      }
    },
  });
  ctx.postMessage({ type: "result", result } satisfies WorkerOut);
};
