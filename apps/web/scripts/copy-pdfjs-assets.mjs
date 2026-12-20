// Copy pdf.js character maps and standard fonts into public/ so the checker can read text in
// CJK and standard-14 fonts without any network request to another site.
import { cpSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const pkg = dirname(require.resolve("pdfjs-dist/package.json"));
const out = join(dirname(fileURLToPath(import.meta.url)), "..", "public", "pdfjs");
mkdirSync(out, { recursive: true });
cpSync(join(pkg, "cmaps"), join(out, "cmaps"), { recursive: true });
cpSync(join(pkg, "standard_fonts"), join(out, "standard_fonts"), { recursive: true });
cpSync(join(pkg, "wasm"), join(out, "wasm"), { recursive: true });
console.log("pdf.js assets copied to", out);
