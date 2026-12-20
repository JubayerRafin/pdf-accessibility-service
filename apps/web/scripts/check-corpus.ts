/**
 * Run the checker on every file in eval/corpus/manifest.json and sort each into:
 *   full     every check ran
 *   partial  a report, but some checks could not run (listed per file)
 *   message  a clear message instead of a report (password, too large, not a PDF)
 *   failed   the checker crashed, hung past the time limit, or broke the file's expectation
 * Writes eval/results/corpus.json and prints a summary. Exit code 1 when any file failed.
 * Usage: pnpm --filter web check:corpus [--reader pdf.js] [--out name.json] [--timeout 60]
 */
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { availableParallelism } from "node:os";
import { join, resolve } from "node:path";
import { Worker } from "node:worker_threads";

const ROOT = resolve(import.meta.dirname, "../../..");
const DATA = join(ROOT, "eval/datasets/corpus");
const argv = process.argv.slice(2).filter((a) => a !== "--");
const opt = (k: string, d: string) => (argv.includes(k) ? argv[argv.indexOf(k) + 1] : d);
const reader = opt("--reader", "auto") as "auto" | "pdf.js";
const outName = opt("--out", reader === "pdf.js" ? "corpus-pdfjs.json" : "corpus.json");
const timeoutMs = Number(opt("--timeout", "60")) * 1000;

interface Entry {
  id: string;
  path: string;
  source: string;
  expect: string;
  kinds?: string[];
}
interface Result {
  score?: number | null;
  coverage?: number;
  reader?: string;
  unknown?: string[];
  checks?: Record<string, string>;
  structError?: string;
  error?: string;
  debug?: string;
  crash?: string;
  ms: number;
}

const manifest = JSON.parse(readFileSync(join(ROOT, "eval/corpus/manifest.json"), "utf8")) as {
  files: Entry[];
};
const files = manifest.files.filter((f) => existsSync(join(DATA, f.path)));
const missing = manifest.files.length - files.length;

function newWorker() {
  return new Worker(new URL("./corpus-worker.ts", import.meta.url), { execArgv: ["--import", "tsx"] });
}

async function checkAll(): Promise<Map<string, Result>> {
  const results = new Map<string, Result>();
  let next = 0;
  const lanes = Math.max(1, Math.min(4, availableParallelism() - 1));
  const lane = async () => {
    let w = newWorker();
    while (next < files.length) {
      const f = files[next++];
      const res = await new Promise<Result>((done) => {
        const timer = setTimeout(() => {
          w.removeAllListeners();
          void w.terminate();
          w = newWorker();
          done({ crash: `timed out after ${timeoutMs / 1000} s`, ms: timeoutMs });
        }, timeoutMs);
        w.once("message", (m: Result) => {
          clearTimeout(timer);
          w.removeAllListeners("error");
          done(m);
        });
        w.once("error", (e) => {
          clearTimeout(timer);
          w.removeAllListeners("message");
          w = newWorker();
          done({ crash: String(e).slice(0, 300), ms: 0 });
        });
        w.postMessage({ path: join(DATA, f.path), reader });
      });
      results.set(f.id, res);
      if (results.size % 100 === 0) console.error(`${results.size}/${files.length}`);
    }
    await w.terminate();
  };
  await Promise.all(Array.from({ length: lanes }, lane));
  return results;
}

function outcome(f: Entry, r: Result): { outcome: string; why?: string } {
  if (r.crash) return { outcome: "failed", why: r.crash };
  if (r.error) {
    if (f.expect === "read") return { outcome: "failed", why: `expected a report, got "${r.error}"` };
    if (f.expect.startsWith("message:") && f.expect !== `message:${r.error}`)
      return { outcome: "failed", why: `expected ${f.expect}, got "${r.error}"` };
    return { outcome: "message" };
  }
  if (f.expect.startsWith("message:"))
    return { outcome: "failed", why: `expected ${f.expect}, got a report` };
  return r.unknown && r.unknown.length ? { outcome: "partial" } : { outcome: "full" };
}

const t0 = performance.now();
const results = await checkAll();
const rows = files.map((f) => {
  const r = { ...results.get(f.id)! };
  // Per-check statuses are kept only where pdf-lib alone didn't read the file (for
  // corpus_agreement.py); the rest would make the committed results large.
  if (r.reader === "pdf-lib") delete r.checks;
  return { id: f.id, path: f.path, source: f.source, ...outcome(f, r), ...r };
});
const count = (o: string, src?: string) =>
  rows.filter((r) => r.outcome === o && (!src || r.source === src)).length;
const sources = [...new Set(rows.map((r) => r.source))];
const unknownTally: Record<string, number> = {};
for (const r of rows) for (const u of r.unknown ?? []) unknownTally[u] = (unknownTally[u] ?? 0) + 1;
const summary = {
  files: rows.length,
  missing,
  full: count("full"),
  partial: count("partial"),
  message: count("message"),
  failed: count("failed"),
  no_score: rows.filter((r) => r.outcome === "partial" && r.score === null).length,
  structure_unread: rows.filter((r) => !r.error && !r.crash && (r.reader === "none" || !r.reader)).length,
  read_by: Object.fromEntries(
    [...new Set(rows.map((r) => r.reader).filter(Boolean))].map((k) => [
      k,
      rows.filter((r) => r.reader === k).length,
    ]),
  ),
  unchecked_by_check: unknownTally,
  by_source: Object.fromEntries(
    sources.map((s) => [
      s,
      {
        full: count("full", s),
        partial: count("partial", s),
        message: count("message", s),
        failed: count("failed", s),
      },
    ]),
  ),
  seconds: Math.round((performance.now() - t0) / 1000),
};
// One file per line keeps the committed results small and easy to diff.
const head = JSON.stringify(
  { generated_at: new Date().toISOString().slice(0, 19) + "Z", reader, summary },
  null,
  1,
);
writeFileSync(
  join(ROOT, "eval/results", outName),
  head.slice(0, -2) +
    ',\n "files": [\n' +
    rows.map((r) => "  " + JSON.stringify(r)).join(",\n") +
    "\n ]\n}\n",
);
console.log(JSON.stringify(summary, null, 1));
for (const r of rows.filter((x) => x.outcome === "failed")) console.log(`FAILED ${r.path}: ${r.why}`);
process.exit(summary.failed || missing ? 1 : 0);
