// How much JavaScript the landing page asks a modern browser to download before anyone touches it:
// every script and script preload in the built HTML of "/", gzipped at level 9. The `nomodule`
// polyfill script is left out because modern browsers skip it. Runs after `next build`, with no
// browser, so it is quick enough to fail CI on.
//
//   node scripts/landing-weight.mjs [--max-kib 140]
import { readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";

const args = process.argv.slice(2);
const i = args.indexOf("--max-kib");
const maxKiB = i === -1 ? Infinity : Number(args[i + 1]);

const html = readFileSync(".next/server/app/index.html", "utf8");
const tags = html.match(/<(script|link)\b[^>]*>/g) ?? [];
const urls = new Set();
for (const tag of tags) {
  if (/\bnomodule\b/i.test(tag)) continue;
  const m = tag.match(/(?:src|href)="(\/_next\/static\/[^"]+\.js)"/);
  if (m) urls.add(m[1]);
}

let total = 0;
for (const url of urls) {
  const gz = gzipSync(readFileSync(`.next/static/${url.slice("/_next/static/".length)}`), {
    level: 9,
  }).length;
  total += gz;
  console.log(`${(gz / 1024).toFixed(1).padStart(7)} KiB  ${url}`);
}
const totalKiB = total / 1024;
console.log(`${totalKiB.toFixed(1).padStart(7)} KiB  landing JavaScript, gzipped (${urls.size} files)`);
if (totalKiB > maxKiB) {
  console.error(`Over the budget of ${maxKiB} KiB.`);
  process.exit(1);
}
