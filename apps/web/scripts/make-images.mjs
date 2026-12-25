// Draws the picture shown when a link is shared, and the icons for browsers that can't use icon.svg:
//   node scripts/make-images.mjs
// Run it again after changing the name, the colours or the font. The results are committed.
import { chromium } from "@playwright/test";
import { readFileSync, writeFileSync } from "node:fs";

const font = readFileSync("src/app/fonts/SchibstedGrotesk-Latin-400-700.woff2").toString("base64");
const icon = readFileSync("src/app/icon.svg", "utf8");
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });

async function draw(width, height, html) {
  const page = await browser.newPage({ viewport: { width, height } });
  await page.setContent(
    `<style>@font-face{font-family:S;src:url(data:font/woff2;base64,${font});font-weight:400 700}
     *{margin:0;box-sizing:border-box}body{width:${width}px;height:${height}px;font-family:S;color:#111}
     svg{width:100%;height:100%;display:block}</style>${html}`,
  );
  await page.evaluate(() => document.fonts.ready);
  const png = await page.screenshot({ omitBackground: true });
  await page.close();
  return png;
}

writeFileSync(
  "public/share.png",
  await draw(
    1200,
    630,
    `<div style="height:100%;background:#FFD23F;padding:64px 72px;display:flex;flex-direction:column;justify-content:space-between">
       <p style="font-size:40px;font-weight:700">Readable PDFs</p>
       <p style="font-size:104px;font-weight:700;line-height:1;letter-spacing:-.035em">Can everyone<br>read your PDF?</p>
       <p style="font-size:36px;background:#fff;border:4px solid #111;border-radius:8px;padding:20px 28px">Check it free. We fix it, and a person reviews every file.</p>
     </div>`,
  ),
);
writeFileSync("src/app/apple-icon.png", await draw(180, 180, icon.replace('rx="4"', "")));

// An .ico file may hold a PNG: a 6-byte header, one 16-byte entry, then the picture.
const small = await draw(48, 48, icon);
const head = Buffer.alloc(22);
head.writeUInt16LE(1, 2);
head.writeUInt16LE(1, 4);
head.writeUInt8(48, 6);
head.writeUInt8(48, 7);
head.writeUInt16LE(1, 10);
head.writeUInt16LE(32, 12);
head.writeUInt32LE(small.length, 14);
head.writeUInt32LE(22, 18);
writeFileSync("src/app/favicon.ico", Buffer.concat([head, small]));
await browser.close();
