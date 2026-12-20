const fs = require('fs');
const pdfjsLib = require('pdfjs-dist/legacy/build/pdf.js');
const PDFLib = require('pdf-lib');
const A11Y = require(process.argv[2]);
(async () => {
  for (const f of process.argv.slice(3)) {
    const r = await A11Y.analyzePdf(new Uint8Array(fs.readFileSync(f)), { pdfjsLib, PDFLib });
    console.log('\n=== ' + f.split('/').pop(), r.error ? r : `score ${r.score} (${r.grade}) pages ${r.pages} images ${r.images} pdfua '${r.pdfua}' structErr '${r.structError}'`);
    if (r.checks) for (const c of r.checks) console.log(`  ${c.status.padEnd(7)} ${c.id.padEnd(13)} ${c.detail}`);
  }
})().catch(e => { console.error(e); process.exit(1); });
