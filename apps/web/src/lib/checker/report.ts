import { DISCLAIMER } from "./disclaimer";
import type { Report, Status } from "./types";

const esc = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

const WORD: Record<Status, string> = {
  pass: "Passed",
  warn: "Check",
  fail: "Problem",
  na: "Not applicable",
  unknown: "Could not check",
};
const ORDER: Status[] = ["fail", "warn", "unknown", "pass", "na"];

/** A self-contained, accessible HTML report. Built in the browser; the PDF is never uploaded. */
export function reportHtml(r: Report, fileName: string, checkedAt: Date): string {
  const sorted = [...r.checks].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
  const rows = sorted
    .map(
      (c) => `<li class="${c.status}">
  <h3><span class="status">${WORD[c.status]}:</span> ${esc(c.label)}</h3>
  <p>${esc(c.detail)}</p>
  ${c.status === "fail" || c.status === "warn" ? `<p><strong>Why it matters.</strong> ${esc(c.why)}</p><p><strong>How to fix it.</strong> ${esc(c.fix)}</p>` : ""}
  <p class="refs">${esc(c.refs)}</p>
</li>`,
    )
    .join("\n");
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PDF accessibility report: ${esc(fileName)}</title>
<style>
body{font:16px/1.55 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#0e1630;background:#fff}
h1{font-size:1.6rem;margin-bottom:.25rem}h2{margin-top:2rem}h3{font-size:1.05rem;margin:.2rem 0}
ul{list-style:none;padding:0}li{border-left:4px solid #9aa8c7;padding:.5rem 0 .5rem 1rem;margin:0 0 1rem}
li.fail{border-color:#b91c1c}li.warn{border-color:#a16207}li.pass{border-color:#047857}
.status{font-weight:700}.refs{color:#4b5563;font-size:.85rem}.score{font-size:2.5rem;font-weight:700}
.disclaimer{background:#f3f4f6;padding:1rem;border-radius:8px}
</style>
</head>
<body>
<main>
<h1>PDF accessibility report</h1>
<p>File: ${esc(fileName)}. Checked ${esc(checkedAt.toISOString().slice(0, 16).replace("T", " "))} UTC on this device; the file was not uploaded.</p>
${r.score === null ? `<p><span class="score">No score</span>: ${esc(r.grade)}.</p>` : `<p><span class="score">${r.score}</span> out of 100: ${esc(r.grade)}.</p>`}
<p>${r.counts.fail} problem(s), ${r.counts.warn} item(s) to check, ${r.counts.unknown} could not be checked, ${r.counts.pass} passed, ${r.counts.na} not applicable. ${r.pages} page(s).</p>
${r.counts.unknown ? `<p>${r.coverage}% of what the checker looks for could be checked in this file. Checks that could not run count as not passed, so a score is a floor, never a guess upward.</p>` : ""}
<p class="disclaimer">${esc(DISCLAIMER)}</p>
<h2>Results</h2>
<ul>
${rows}
</ul>
</main>
</body>
</html>`;
}
