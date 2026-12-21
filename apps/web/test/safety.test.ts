/* Files built to freeze the reader are refused before pdf.js opens the pages (src/lib/checker/safety.ts).
   The same kinds of file as the engine's hostile set (engine/tests/hostile.py), made smaller. */
import { deflateSync } from "node:zlib";

import * as PDFLib from "pdf-lib";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";
import { describe, expect, it } from "vitest";

import { analyzePdf, isError } from "../src/lib/checker";
import { inflatedSize, LIMITS, safetyProblem } from "../src/lib/checker/safety";

const libs = { pdfjs: pdfjs as unknown as typeof import("pdfjs-dist"), PDFLib };
const MB = 1024 * 1024;

async function pdfWith(build: (doc: PDFLib.PDFDocument, page: PDFLib.PDFPage) => void): Promise<Uint8Array> {
  const doc = await PDFLib.PDFDocument.create();
  const page = doc.addPage([612, 792]);
  page.drawText("Hello", { x: 72, y: 720, size: 24 });
  build(doc, page);
  return doc.save({ useObjectStreams: false });
}

function flateStream(doc: PDFLib.PDFDocument, data: Uint8Array, extra: Record<string, unknown> = {}) {
  const dict = doc.context.obj({ Filter: "FlateDecode", ...extra }) as PDFLib.PDFDict;
  return doc.context.register(PDFLib.PDFRawStream.of(dict, deflateSync(data, { level: 9 })));
}

const zeros = (n: number) => new Uint8Array(n);

describe("checker safety", () => {
  it("measures how far a stream inflates without keeping it", async () => {
    const raw = deflateSync(zeros(20 * MB), { level: 9 });
    expect(raw.byteLength).toBeLessThan(MB);
    const size = await inflatedSize(raw, 5 * MB);
    expect(size).toBeGreaterThan(5 * MB);
    expect(size).toBeLessThan(6 * MB); // stopped soon after the cap
    expect(await inflatedSize(deflateSync(zeros(1000)), 5 * MB)).toBe(1000);
  });

  it("refuses a page whose drawing instructions inflate past the limit", async () => {
    const bytes = await pdfWith((doc, page) => {
      const bomb = flateStream(doc, zeros((LIMITS.maxContentMbPerPage + 8) * MB));
      const node = page.node;
      node.set(PDFLib.PDFName.of("Contents"), doc.context.obj([node.get(PDFLib.PDFName.of("Contents"))!, bomb]));
    });
    expect(bytes.byteLength).toBeLessThan(MB);
    const t0 = Date.now();
    const r = await analyzePdf(bytes, libs);
    expect(Date.now() - t0).toBeLessThan(15_000);
    expect(isError(r) && r.error).toBe("too_complex");
    expect(isError(r) && r.message).toMatch(/page 1 has more than 48 MB of drawing instructions/);
  });

  it("refuses a picture that would take gigabytes once opened", async () => {
    const bytes = await pdfWith((doc, page) => {
      const img = flateStream(doc, zeros(1000), {
        Type: "XObject",
        Subtype: "Image",
        Width: 40000,
        Height: 40000,
        ColorSpace: "DeviceRGB",
        BitsPerComponent: 8,
      });
      page.node.setXObject(PDFLib.PDFName.of("Im1"), img);
    });
    const r = await analyzePdf(bytes, libs);
    expect(isError(r) && r.error).toBe("too_complex");
    expect(isError(r) && r.message).toMatch(/a picture in it takes 4,578 MB/);
  });

  it("refuses a page larger than the format allows", async () => {
    const bytes = await pdfWith((doc, page) => {
      page.setMediaBox(0, 0, 20000, 20000);
      page.node.set(PDFLib.PDFName.of("UserUnit"), PDFLib.PDFNumber.of(10));
    });
    const r = await analyzePdf(bytes, libs);
    expect(isError(r) && r.message).toMatch(/page 1 is 2,778 inches wide or tall/);
  });

  it("stops at a form that draws itself", async () => {
    const bytes = await pdfWith((doc, page) => {
      const formDict = doc.context.obj({ Type: "XObject", Subtype: "Form", BBox: [0, 0, 10, 10] }) as PDFLib.PDFDict;
      const form = PDFLib.PDFRawStream.of(formDict, new TextEncoder().encode("/Fm1 Do"));
      const ref = doc.context.register(form);
      formDict.set(PDFLib.PDFName.of("Resources"), doc.context.obj({ XObject: { Fm1: ref } }));
      page.node.setXObject(PDFLib.PDFName.of("Fm1"), ref);
    });
    const doc = await PDFLib.PDFDocument.load(bytes);
    expect(await safetyProblem(doc, PDFLib)).toBe("");
  });

  it("lets an ordinary file through", async () => {
    const bytes = await pdfWith(() => undefined);
    const r = await analyzePdf(bytes, libs);
    expect(isError(r)).toBe(false);
  });
});
