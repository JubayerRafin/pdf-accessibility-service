import { readFileSync } from "node:fs";
import { join } from "node:path";

import * as PDFLib from "pdf-lib";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";
import { describe, expect, it } from "vitest";

import { analyzePdf, CHECK_IDS, isError, reportHtml, type Report } from "../src/lib/checker";
import { DISCLAIMER } from "../src/lib/checker/disclaimer";
import { good, bad } from "../src/lib/checker/samples";

const SAMPLES = join(__dirname, "../../../reference/pdf-a11y-prototype/samples");
const read = (f: string) => new Uint8Array(readFileSync(join(SAMPLES, f)));
const libs = { pdfjs: pdfjs as unknown as typeof import("pdfjs-dist"), PDFLib };

async function check(bytes: Uint8Array): Promise<Report> {
  const r = await analyzePdf(bytes, libs);
  if (isError(r)) throw new Error(r.message);
  return r;
}
const status = (r: Report, id: string) => r.checks.find((c) => c.id === id)!.status;

describe("checker on the prototype samples", () => {
  it("runs 25 checks with copy for each", async () => {
    const r = await check(read("1-tagged-report.pdf"));
    expect(CHECK_IDS).toHaveLength(25);
    expect(r.checks.map((c) => c.id).sort()).toEqual([...CHECK_IDS].sort());
    for (const c of r.checks) expect(c.why.length && c.fix.length && c.label.length).toBeTruthy();
  });

  it("gives the tagged report a high score", async () => {
    const r = await check(read("1-tagged-report.pdf"));
    expect(r.counts.fail).toBe(0);
    expect(r.score).toBeGreaterThanOrEqual(90);
    expect(status(r, "metadata")).toBe("pass");
    expect(status(r, "fonts")).toBe("pass");
  });

  it("flags a picture without a description", async () => {
    const r = await check(read("2-tagged-picture-missing-description.pdf"));
    expect(status(r, "alt")).toBe("fail");
    expect(status(r, "tagged")).toBe("pass");
  });

  it("caps an untagged file below 50", async () => {
    const r = await check(read("3-untagged-report.pdf"));
    expect(status(r, "tagged")).toBe("fail");
    expect(status(r, "contentTagged")).toBe("fail");
    expect(r.score).toBeLessThan(50);
  });

  it("recognises a scan", async () => {
    const r = await check(read("4-scanned-report.pdf"));
    expect(status(r, "text")).toBe("fail");
    expect(r.score).toBeLessThan(20);
  });

  it("finds form, title and bookmark problems in the long form", async () => {
    const r = await check(read("5-long-untagged-form.pdf"));
    expect(status(r, "title")).toBe("warn");
    expect(status(r, "bookmarks")).toBe("fail");
    expect(status(r, "tabOrder")).toBe("fail");
    expect(status(r, "formFields")).toBe("fail");
    expect(status(r, "formTags")).toBe("fail");
    expect(status(r, "fonts")).toBe("fail"); // standard 14 Helvetica is not embedded
  });

  it("explains a password-protected file", async () => {
    const r = await analyzePdf(read("6-password-protected.pdf"), libs);
    expect(isError(r) && r.error).toBe("password");
  });

  it("rejects a file that is not a PDF", async () => {
    const r = await analyzePdf(new TextEncoder().encode("hello, I am just text"), libs);
    expect(isError(r) && r.error).toBe("unreadable");
  });

  it("reports progress", async () => {
    const seen: string[] = [];
    await analyzePdf(read("5-long-untagged-form.pdf"), {
      ...libs,
      onProgress: (d, t, p) => void seen.push(`${p}:${d}/${t}`),
    });
    expect(seen).toContain("pages:25/25");
    expect(seen.at(-1)).toBe("structure:0/1");
  });
});

describe("built-in samples", () => {
  it("good sample scores high, bad sample scores low", async () => {
    const g = await check(await good(PDFLib));
    const b = await check(await bad(PDFLib));
    expect(g.score!).toBeGreaterThan(b.score!);
    expect(b.score).toBeLessThan(50);
  });
});

describe("report", () => {
  it("escapes the file name and includes the disclaimer", async () => {
    const r = await check(read("3-untagged-report.pdf"));
    const html = reportHtml(r, '<script>alert("x")</script>.pdf', new Date("2026-12-20T00:00:00Z"));
    expect(html).not.toContain("<script>alert");
    expect(html).toContain(DISCLAIMER.slice(0, 40));
    expect(html).toMatch(/lang="en"/);
  });

  it("disclaimer matches docs/disclaimer.md", () => {
    const md = readFileSync(join(__dirname, "../../../docs/disclaimer.md"), "utf8");
    expect(md).toContain(DISCLAIMER);
  });

  it("never claims compliance", async () => {
    const r = await check(read("1-tagged-report.pdf"));
    const text = JSON.stringify(r) + reportHtml(r, "a.pdf", new Date());
    expect(text).not.toMatch(/\b(compliant|certified|guaranteed|100% accessible)\b/i);
  });
});
