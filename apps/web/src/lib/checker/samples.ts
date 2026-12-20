/* Builds two small sample PDFs in memory with pdf-lib, so the checker can be tried without a
   PDF at hand. good(): tagged, titled, language set, picture described. bad(): the same page
   with no tags, no title and no language. */
type PDFLibModule = typeof import("pdf-lib");

const TEXT = {
  h1: "Riverside Town Library",
  p1: [
    "This sample report shows how residents used the library in 2026.",
    "Visits grew every year, reaching 360,000.",
  ],
  h2: "Plans for 2027",
  p2: ["Longer Saturday hours and a quiet study room."],
};

// A tiny bar chart as raw RGB pixels (no image codec needed).
function chartPixels(w: number, h: number): Uint8Array {
  const px = new Uint8Array(w * h * 3).fill(255);
  const bars = [0.35, 0.5, 0.7, 0.95];
  const bw = Math.floor(w / 6);
  bars.forEach((v, i) => {
    const x0 = Math.floor(w / 10) + i * Math.floor(w / 4.6);
    const top = Math.floor(h * (1 - v));
    for (let y = top; y < h - 2; y++)
      for (let x = x0; x < x0 + bw; x++) {
        const o = (y * w + x) * 3;
        px[o] = 30;
        px[o + 1] = 110;
        px[o + 2] = 210;
      }
  });
  for (let x = 0; x < w; x++) {
    const o = ((h - 2) * w + x) * 3;
    px[o] = px[o + 1] = px[o + 2] = 60;
  }
  return px;
}

async function build(L: PDFLibModule, tagged: boolean): Promise<Uint8Array> {
  const {
    PDFDocument,
    StandardFonts,
    PDFName,
    PDFNumber,
    PDFOperator,
    PDFOperatorNames: Op,
    PDFHexString,
  } = L;
  const doc = await PDFDocument.create();
  const ctx = doc.context;
  const page = doc.addPage([595, 842]);
  const font = await doc.embedFont(StandardFonts.Helvetica);
  const bold = await doc.embedFont(StandardFonts.HelveticaBold);
  let mcid = 0;
  const elems: { tag: string; mcid: number; extra?: Record<string, unknown> }[] = [];
  const begin = (tag: string) => {
    if (tagged)
      page.pushOperators(
        PDFOperator.of(Op.BeginMarkedContentSequence, [PDFName.of(tag), ctx.obj({ MCID: mcid }) as never]),
      );
  };
  const end = (tag: string, extra?: Record<string, unknown>) => {
    if (!tagged) return;
    page.pushOperators(PDFOperator.of(Op.EndMarkedContent));
    elems.push({ tag, mcid: mcid++, extra });
  };
  let y = 770;
  const line = (txt: string, f: typeof font, size: number, gap: number) => {
    page.drawText(txt, { x: 56, y, size, font: f, color: L.rgb(0.1, 0.1, 0.15) });
    y -= gap;
  };
  begin("H1");
  line(TEXT.h1, bold, 24, 40);
  end("H1");
  begin("P");
  TEXT.p1.forEach((t) => line(t, font, 12, 18));
  end("P");
  y -= 10;
  const W = 160,
    H = 80;
  const img = ctx.register(
    ctx.stream(chartPixels(W, H), {
      Type: "XObject",
      Subtype: "Image",
      Width: W,
      Height: H,
      ColorSpace: "DeviceRGB",
      BitsPerComponent: 8,
    }),
  );
  const name = page.node.newXObject("Im", img);
  y -= 160;
  begin("Figure");
  page.pushOperators(
    L.pushGraphicsState(),
    L.concatTransformationMatrix(320, 0, 0, 160, 56, y),
    L.drawObject(name),
    L.popGraphicsState(),
  );
  end("Figure", {
    Alt: PDFHexString.fromText(
      "Bar chart: library visits rose every year from 2023 to 2026, reaching 360,000.",
    ),
  });
  y -= 40;
  begin("H2");
  line(TEXT.h2, bold, 18, 30);
  end("H2");
  begin("P");
  TEXT.p2.forEach((t) => line(t, font, 12, 18));
  end("P");

  if (tagged) {
    doc.setTitle("Riverside Town Library sample report", { showInWindowTitleBar: true });
    doc.setLanguage("en-US");
    const rootRef = ctx.nextRef();
    const docElRef = ctx.nextRef();
    const kids = elems.map((e) =>
      ctx.register(
        ctx.obj({
          Type: "StructElem",
          S: e.tag,
          P: docElRef,
          Pg: page.ref,
          K: e.mcid,
          ...(e.extra ?? {}),
        } as never),
      ),
    );
    ctx.assign(docElRef, ctx.obj({ Type: "StructElem", S: "Document", P: rootRef, K: kids }));
    ctx.assign(
      rootRef,
      ctx.obj({
        Type: "StructTreeRoot",
        K: [docElRef],
        ParentTree: ctx.obj({ Nums: [0, kids] }),
        ParentTreeNextKey: 1,
      }),
    );
    page.node.set(PDFName.of("StructParents"), PDFNumber.of(0));
    page.node.set(PDFName.of("Tabs"), PDFName.of("S"));
    doc.catalog.set(PDFName.of("StructTreeRoot"), rootRef);
    doc.catalog.set(PDFName.of("MarkInfo"), ctx.obj({ Marked: true }));
  }
  return doc.save({ useObjectStreams: false });
}

export const good = (L: PDFLibModule) => build(L, true);
export const bad = (L: PDFLibModule) => build(L, false);
