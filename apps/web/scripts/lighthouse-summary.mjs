// Summarise the Lighthouse runs that `lhci autorun` saved in .lighthouseci/.
// Prints the median of each measure per page, writes it to the GitHub job summary when there
// is one, and saves it as JSON so a run can be compared with an earlier one.
//
//   node scripts/lighthouse-summary.mjs [--dir .lighthouseci] [--out .lighthouseci/summary.json]
import { appendFileSync, existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const args = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = args.indexOf(name);
  return i === -1 ? fallback : args[i + 1];
};
const dir = opt("--dir", ".lighthouseci");
const out = opt("--out", join(dir, "summary.json"));

const median = (xs) => {
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};
const kib = (bytes) => Math.round((bytes / 1024) * 10) / 10;

// lhci writes a manifest; plain `lighthouse --output=json` runs are read from the folder.
const manifest = existsSync(join(dir, "manifest.json"))
  ? JSON.parse(readFileSync(join(dir, "manifest.json"), "utf8"))
  : readdirSync(dir)
      .filter((f) => f.endsWith(".json") && f !== "summary.json")
      .map((f) => ({ jsonPath: join(dir, f) }));
const byUrl = new Map();
let settings = "";
for (const entry of manifest) {
  const lhr = JSON.parse(readFileSync(entry.jsonPath, "utf8"));
  const c = lhr.configSettings;
  settings =
    `Lighthouse ${lhr.lighthouseVersion}, ${c.formFactor}, throttling ${c.throttlingMethod} ` +
    `(RTT ${c.throttling.rttMs} ms, ${c.throttling.throughputKbps} Kbps, CPU x${c.throttling.cpuSlowdownMultiplier})`;
  const path = new URL(lhr.finalDisplayedUrl ?? lhr.requestedUrl).pathname;
  const items = lhr.audits["resource-summary"]?.details?.items ?? [];
  const bytes = (type) => items.find((i) => i.resourceType === type)?.transferSize ?? 0;
  const lcpEl = JSON.stringify(lhr.audits["largest-contentful-paint-element"]?.details ?? {}).match(
    /"snippet":"((?:[^"\\]|\\.)*)"/,
  )?.[1];
  const run = {
    performance: lhr.categories.performance.score * 100,
    accessibility: lhr.categories.accessibility.score * 100,
    bestPractices: (lhr.categories["best-practices"]?.score ?? NaN) * 100,
    bestPracticeMisses: (lhr.categories["best-practices"]?.auditRefs ?? [])
      .filter((a) => a.weight > 0 && lhr.audits[a.id].score !== null && lhr.audits[a.id].score < 1)
      .map((a) => a.id),
    lcpMs: lhr.audits["largest-contentful-paint"].numericValue,
    observedLcpMs: lhr.audits.metrics?.details?.items?.[0]?.observedLargestContentfulPaint ?? 0,
    fcpMs: lhr.audits["first-contentful-paint"].numericValue,
    tbtMs: lhr.audits["total-blocking-time"].numericValue,
    cls: lhr.audits["cumulative-layout-shift"].numericValue,
    scriptKiB: kib(bytes("script")),
    fontKiB: kib(bytes("font")),
    totalKiB: kib(bytes("total")),
    lcpElement: lcpEl ?? "",
    requests: (lhr.audits["network-requests"]?.details?.items ?? []).map((r) => ({
      url: r.url.replace(/^https?:\/\/[^/]+/, ""),
      type: r.resourceType,
      priority: r.priority,
      kib: kib(r.transferSize ?? 0),
      startMs: Math.round(r.networkRequestTime ?? r.startTime ?? 0),
    })),
  };
  if (!byUrl.has(path)) byUrl.set(path, []);
  byUrl.get(path).push(run);
}

const pages = [...byUrl].map(([path, runs]) => {
  const pick = (k) => median(runs.map((r) => r[k]));
  return {
    path,
    runs: runs.length,
    performance: pick("performance"),
    accessibility: Math.min(...runs.map((r) => r.accessibility)),
    bestPractices: Math.min(...runs.map((r) => r.bestPractices)),
    lcpMs: Math.round(pick("lcpMs")),
    fcpMs: Math.round(pick("fcpMs")),
    observedLcpMs: Math.round(pick("observedLcpMs")),
    tbtMs: Math.round(pick("tbtMs")),
    cls: Math.max(...runs.map((r) => r.cls)),
    scriptKiB: pick("scriptKiB"),
    fontKiB: pick("fontKiB"),
    totalKiB: pick("totalKiB"),
    lcpElement: runs[0].lcpElement,
    bestPracticeMisses: [...new Set(runs.flatMap((r) => r.bestPracticeMisses))],
    requests: runs[0].requests,
  };
});

const rows = pages.map(
  (p) =>
    `| ${p.path} | ${p.runs} | ${p.performance} | ${p.accessibility} | ${Number.isNaN(p.bestPractices) ? "-" : p.bestPractices} | ${(p.lcpMs / 1000).toFixed(2)} s | ` +
    `${(p.fcpMs / 1000).toFixed(2)} s | ${p.tbtMs} ms | ${p.cls.toFixed(3)} | ${p.scriptKiB} | ${p.fontKiB} | ${p.totalKiB} |`,
);
const md = [
  "### Lighthouse, median of runs",
  "",
  settings,
  "",
  "| Page | Runs | Perf | A11y (lowest) | Best practices (lowest) | LCP | FCP | TBT | CLS (highest) | JS KiB | Fonts KiB | Total KiB |",
  "|---|---|---|---|---|---|---|---|---|---|---|---|",
  ...rows,
  "",
  "Sizes are bytes sent over the network (gzip from `next start`), in KiB.",
  "",
  ...pages.map(
    (p) => `- Unthrottled LCP on ${p.path} (as observed on the CI machine): ${p.observedLcpMs} ms`,
  ),
  ...pages
    .filter((p) => p.bestPracticeMisses.length)
    .map((p) => `- Best-practice audits not passed on ${p.path}: ${p.bestPracticeMisses.join(", ")}`),
  ...pages.map((p) => `- LCP element on ${p.path}: \`${p.lcpElement.replace(/`/g, "'").slice(0, 160)}\``),
  "",
].join("\n");

console.log(md);
for (const p of pages) {
  console.log(`Requests on ${p.path} (first run):`);
  for (const r of p.requests)
    console.log(
      `  ${String(r.startMs).padStart(5)} ms  ${r.priority.padEnd(8)} ${String(r.kib).padStart(7)} KiB  ${r.type.padEnd(10)} ${r.url}`,
    );
}
if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, md);
writeFileSync(
  out,
  JSON.stringify(
    pages.map((p) => ({ ...p, requests: undefined })),
    null,
    2,
  ) + "\n",
);
