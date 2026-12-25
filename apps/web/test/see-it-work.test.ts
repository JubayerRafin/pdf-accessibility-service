import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import * as PDFLib from "pdf-lib";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";
import { describe, expect, it } from "vitest";

import { analyzePdf, isError } from "@/lib/checker";
import { clock, DEMO_FILES, lineAt, results } from "@/lib/see-it-work";

const PUBLIC = resolve(import.meta.dirname, "../public");
const PDFJS = resolve(import.meta.dirname, "../node_modules/pdfjs-dist");
const saved = (path: string) => readFileSync(join(PUBLIC, path));

describe("see it work: player helpers", () => {
  it("finds the line being read", () => {
    const lines = [{ at: 0 }, { at: 2 }, { at: 5.5 }];
    expect(lineAt(lines, 0)).toBe(0);
    expect(lineAt(lines, 1.99)).toBe(1); // a browser can land a hair before the line's start
    expect(lineAt(lines, 1.9)).toBe(0);
    expect(lineAt(lines, 99)).toBe(2);
    expect(lineAt([], 1)).toBe(-1);
  });

  it("writes times the way a clock does", () => {
    expect([0, 9.4, 75, 600].map(clock)).toEqual(["0:00", "0:09", "1:15", "10:00"]);
  });
});

describe.each(DEMO_FILES.map((f) => [f.slug, f] as const))("see it work: %s", (_, f) => {
  it("has every file the page asks for", () => {
    for (const v of [f.before, f.after]) {
      expect(existsSync(join(PUBLIC, v.pdf))).toBe(true);
      expect(existsSync(join(PUBLIC, v.audio.src))).toBe(true);
    }
    expect(existsSync(join(PUBLIC, f.picture.src))).toBe(true);
  });

  it("starts each line after the one before it, inside the sound", () => {
    for (const v of [f.before, f.after]) {
      expect(v.lines[0].at).toBe(0);
      for (let i = 1; i < v.lines.length; i++) expect(v.lines[i].at).toBeGreaterThan(v.lines[i - 1].at);
      expect(v.audio.seconds).toBeGreaterThan(v.lines.at(-1)!.at);
      // constant 48 kbit/s, so the size says how long the sound really is
      expect(Math.abs(saved(v.audio.src).length / 6000 - v.audio.seconds)).toBeLessThan(1.5);
    }
  });

  it("marks places that are on the page", () => {
    for (const { box } of [...f.before.lines, ...f.after.lines].filter((l) => l.box.length)) {
      const [x, y, w, h] = box;
      expect(Math.min(...box)).toBeGreaterThanOrEqual(0);
      expect(x + w).toBeLessThanOrEqual(100);
      expect(y + h).toBeLessThanOrEqual(100);
    }
  });

  it("announces nothing for a file without tags, and headings once it is fixed", () => {
    const said = (v: typeof f.before) => v.lines.slice(1).flatMap((l) => l.parts.filter((p) => "say" in p));
    if (!f.before.tagged) expect(said(f.before)).toEqual([]);
    expect(JSON.stringify(said(f.after))).toContain("Heading level 1");
    expect(JSON.stringify(f.after.lines)).not.toMatch(/Description needed|Blank|Ɵ/);
  });

  it("shows the scores the checker really gives these files", async () => {
    for (const v of [f.before, f.after]) {
      const r = await analyzePdf(new Uint8Array(saved(v.pdf)), {
        pdfjs: pdfjs as unknown as typeof import("pdfjs-dist"),
        PDFLib,
        cMapUrl: join(PDFJS, "cmaps") + "/",
        standardFontDataUrl: join(PDFJS, "standard_fonts") + "/",
        wasmUrl: join(PDFJS, "wasm") + "/",
      });
      if (isError(r)) throw new Error(String(r.error));
      expect(r.score).toBe(v.score);
    }
    expect(f.after.score).toBeGreaterThan(f.before.score);
    expect(f.after.failedRules).toBeLessThan(f.before.failedRules);
    expect(results(f)[0]).toMatchObject({
      before: String(f.before.failedRules),
      after: String(f.after.failedRules),
    });
  });
});
