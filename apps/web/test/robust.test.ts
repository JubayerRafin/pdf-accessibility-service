import { readFileSync } from "node:fs";
import { join } from "node:path";

import * as PDFLib from "pdf-lib";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";
import { describe, expect, it } from "vitest";

import {
  analyzePdf,
  COPY,
  isError,
  reportHtml,
  score,
  WEIGHT,
  type CheckResult,
  type Report,
} from "../src/lib/checker";
import { hiddenText } from "../src/lib/checker/checks";
import { isPlaceholderAlt } from "../src/lib/checker/structure";
import { mcidKey } from "../src/lib/checker/structure-pdfjs";
import type { CheckId, ContentFacts, Status, StructureFacts } from "../src/lib/checker/types";

const FIX = join(__dirname, "fixtures");
const read = (f: string) => new Uint8Array(readFileSync(join(FIX, f)));
const libs = { pdfjs: pdfjs as unknown as typeof import("pdfjs-dist"), PDFLib };

async function check(f: string): Promise<Report> {
  const r = await analyzePdf(read(f), libs);
  if (isError(r)) throw new Error(r.message);
  return r;
}
const status = (r: Report, id: string) => r.checks.find((c) => c.id === id)!.status;

const fake = (statuses: Partial<Record<CheckId, Status>>): CheckResult[] =>
  (Object.keys(WEIGHT) as CheckId[]).map((id) => ({
    id,
    status: statuses[id] ?? "pass",
    detail: "",
    weight: WEIGHT[id],
    ...COPY[id],
  }));

describe("honest score", () => {
  it("never rises because a check could not run", () => {
    const all = score(fake({ fonts: "fail" }));
    const skipped = score(fake({ fonts: "unknown" }));
    expect(skipped.pct).not.toBeNull();
    expect(skipped.pct!).toBeLessThanOrEqual(all.pct! + 0); // unknown earns no more than a fail
    expect(skipped.coverage).toBeLessThan(100);
    expect(skipped.grade).toMatch(/could be checked/);
    expect(score(fake({})).coverage).toBe(100);
  });

  it("gives no score when a core check could not run", () => {
    for (const id of ["tagged", "text", "permissions"] as CheckId[]) {
      const s = score(fake({ [id]: "unknown" }));
      expect(s.pct).toBeNull();
      expect(s.grade).toMatch(/Not enough/);
    }
  });

  it("gives no score when more than a fifth of the weight could not run", () => {
    const s = score(fake({ alt: "unknown", lang: "unknown", title: "unknown" })); // 26 of ~100
    expect(s.pct).toBeNull();
  });

  it("puts 'No score' in the downloadable report", async () => {
    const r = await check("2019-LDTC-Report.pdf");
    const html = reportHtml({ ...r, score: null }, "x.pdf", new Date(0));
    expect(html).toContain("No score");
  });
});

describe("backup reader for files pdf-lib can't open", () => {
  it("reads the encrypted showcase file and no longer scores it 100", async () => {
    const r = await check("2019-LDTC-Report.pdf");
    expect(r.structSource).toBe("pdf.js");
    expect(status(r, "tagged")).toBe("fail"); // veraPDF: 6.2-1, 7.1-11 fail
    expect(status(r, "contentTagged")).toBe("fail"); // 7.1-3
    expect(status(r, "linkTags")).toBe("fail"); // 7.18.5-1
    expect(status(r, "linkText")).toBe("fail"); // 7.18.5-2
    expect(status(r, "lang")).toBe("pass");
    expect(status(r, "fonts")).toBe("pass");
    expect(status(r, "tabOrder")).toBe("unknown"); // pdf.js can't see /Tabs: said, not guessed
    expect(r.score).not.toBeNull();
    expect(r.score!).toBeLessThan(50);
    expect(r.grade).not.toMatch(/^Few common problems/);
    expect(r.coverage).toBeLessThan(100);
  });

  it("reads a Korean tagged file with AES-256 and object streams", async () => {
    const r = await check("libreoffice-writer-tagged-ko--owner-aes256-objstm.pdf");
    expect(r.structSource).toBe("pdf.js");
    expect(r.counts.unknown).toBe(0);
    expect(status(r, "tagged")).toBe("pass");
    expect(status(r, "lang")).toBe("pass");
    expect(r.checks.find((c) => c.id === "lang")!.detail).toContain("ko");
    expect(status(r, "alt")).toBe("pass");
    expect(status(r, "headings")).toBe("pass");
    expect(status(r, "fonts")).toBe("pass");
    expect(r.score!).toBeGreaterThanOrEqual(90);
  });

  it("takes decrypted strings from pdf.js when pdf-lib opens an encrypted file", async () => {
    const r = await check("libreoffice-writer-tagged-en--owner-rc4-40.pdf");
    expect(r.structSource).toBe("pdf-lib+pdf.js");
    expect(r.checks.find((c) => c.id === "lang")!.detail).toBe("Language: en-US");
    expect(status(r, "alt")).toBe("pass");
    expect(status(r, "tabOrder")).not.toBe("unknown");
  });

  it("flags encryption that blocks screen readers (veraPDF 7.16 test files)", async () => {
    const bad = await check("verapdf-7.16-t01-fail-a.pdf");
    expect(bad.structSource).toBe("pdf.js");
    expect(status(bad, "permissions")).toBe("fail");
    expect(bad.score!).toBeLessThan(50); // the old checker could not read it and gave 100
    const good = await check("verapdf-7.16-t01-pass-a.pdf");
    expect(status(good, "permissions")).toBe("pass");
  });

  it("marks tab order as not checked on an encrypted form, and the score is a floor", async () => {
    const r = await check("reportlab-form-en--owner-aes256-objstm.pdf");
    expect(r.structSource).toBe("pdf.js");
    expect(status(r, "tabOrder")).toBe("unknown");
    expect(status(r, "formFields")).toBe("fail"); // one field has no description
    expect(status(r, "fonts")).toBe("fail"); // Helvetica is not embedded
  });

  it("reads a file whose startxref offset is wrong", async () => {
    const r = await check("libreoffice-writer-tagged-en--bad-startxref.pdf");
    expect(r.counts.unknown).toBe(0);
    expect(status(r, "tagged")).toBe("pass");
  });

  it("gives a clear message, not a score, for a cut-off file", async () => {
    const r = await analyzePdf(read("libreoffice-writer-tagged-en--truncated.pdf"), libs);
    expect(isError(r) && r.error).toBe("unreadable");
    expect(isError(r) && r.message).toMatch(/incomplete/);
  });

  it("measures the pdf.js reader alone on a tagged file", async () => {
    const r = await analyzePdf(read("libreoffice-writer-tagged-en--bad-startxref.pdf"), {
      ...libs,
      structureReader: "pdf.js",
    });
    if (isError(r)) throw new Error(r.message);
    expect(r.structSource).toBe("pdf.js");
    expect(status(r, "tagged")).toBe("pass");
    expect(status(r, "contentTagged")).toBe("pass");
  });

  it("turns pdf.js content ids into the content scan's keys", () => {
    expect(mcidKey("p12R_mc3")).toBe("12 0 R:3");
    expect(mcidKey("p7R2_mc0")).toBe("7 2 R:0");
    expect(mcidKey("nonsense")).toBeNull();
  });
});

describe("text hidden inside pictures", () => {
  it("does not give 100 to a file whose body text is tagged as one picture", async () => {
    const r = await check("engine-agenda-text-in-figure.pdf");
    const alt = r.checks.find((c) => c.id === "alt")!;
    expect(alt.status).toBe("fail");
    expect(alt.detail).toMatch(/tagged inside pictures/);
    expect(alt.detail).toMatch(/no description/); // "Description needed" is a placeholder
    expect(r.score).not.toBe(100);
  });

  it("scores the same agenda well once its text is tagged as text", async () => {
    const r = await check("engine-agenda-fixed.pdf");
    expect(status(r, "alt")).toBe("na");
    expect(status(r, "lists")).toBe("pass");
    expect(r.score).toBe(100);
  });

  it("asks for a check when a few labels sit inside a picture", () => {
    const s = { figureMcids: new Set(["5 0 R:1"]) } as unknown as StructureFacts;
    const c = { chars: 5000, textByMcid: { "5 0 R:1": 60, "5 0 R:2": 4000 } } as unknown as ContentFacts;
    expect(hiddenText(s, c).status).toBe("warn");
    expect(hiddenText(s, { ...c, textByMcid: { "5 0 R:1": 30 } }).status).toBe("pass");
    expect(hiddenText(s, { ...c, chars: 1000, textByMcid: { "5 0 R:1": 900 } }).status).toBe("fail");
  });

  it("treats a stand-in description as missing", () => {
    expect(isPlaceholderAlt("Description needed")).toBe(true);
    expect(isPlaceholderAlt(" image. ")).toBe(true);
    expect(isPlaceholderAlt("Bar chart of water use by year")).toBe(false);
  });
});
