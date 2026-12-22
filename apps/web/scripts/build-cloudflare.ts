// Builds the website as plain files for Cloudflare, into out/ (ADR 23):
//
//   pnpm build:cloudflare        then `pnpm preview:cloudflare` to try it on http://localhost:8787
//
// NEXT_PUBLIC_SITE_URL    the site's address (default https://readablepdfs.com)
// NEXT_PUBLIC_ENGINE_URL  the engine's address, once it has a server; until then /upload and
//                         /review are left out
import { spawnSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { cloudflareHeaders } from "../src/lib/site-headers";

const OUT = "out";
const BUILT = join(".next", "server", "app");
const engine = process.env.NEXT_PUBLIC_ENGINE_URL ?? "";
const site = process.env.NEXT_PUBLIC_SITE_URL || "https://readablepdfs.com";

rmSync(OUT, { recursive: true, force: true });
const build = spawnSync(process.execPath, [join("node_modules", "next", "dist", "bin", "next"), "build"], {
  stdio: "inherit",
  env: {
    ...process.env,
    STATIC_EXPORT: "1",
    NEXT_PUBLIC_SITE_URL: site,
    NEXT_PUBLIC_ENGINE_URL: engine,
  },
});
if (build.status !== 0) process.exit(build.status ?? 1);

// A page that answers "not found" is still written as a file, which Cloudflare would serve as a
// normal page (200). Without the file, Cloudflare answers 404 with 404.html.
const removed: string[] = [];
for (const file of readdirSync(BUILT, { recursive: true, encoding: "utf8" })) {
  if (!file.endsWith(".meta") || file.startsWith("_")) continue;
  if (JSON.parse(readFileSync(join(BUILT, file), "utf8")).status !== 404) continue;
  const page = file.slice(0, -".meta".length);
  for (const path of [`${page}.html`, `${page}.txt`, page])
    rmSync(join(OUT, path), { recursive: true, force: true });
  removed.push(`/${page.replaceAll("\\", "/")}`);
}
if (!existsSync(join(OUT, "index.html")) || !existsSync(join(OUT, "404.html")))
  throw new Error("the export has no index.html or 404.html");

writeFileSync(join(OUT, "_headers"), cloudflareHeaders(engine));

console.log(`Site address: ${site}`);
console.log(`Engine: ${engine || "none"}`);
console.log(`Left out (404): ${removed.sort().join(", ") || "nothing"}`);
