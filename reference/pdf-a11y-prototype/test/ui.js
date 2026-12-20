const fs = require('fs'); const path = require('path');
const { JSDOM, VirtualConsole } = require('jsdom');
const src = path.join(__dirname, '../src'), nm = path.join(__dirname, 'node_modules');
let html = fs.readFileSync(src + '/index.html', 'utf8');
const map = {
  'https://cdn.jsdelivr.net/npm/pdf-lib@1.17.1/dist/pdf-lib.min.js': nm + '/pdf-lib/dist/pdf-lib.min.js',
  'https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.min.js': nm + '/pdfjs-dist/build/pdf.min.js',
  'https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.worker.min.js': nm + '/pdfjs-dist/build/pdf.worker.min.js',
  'core.js': src + '/core.js', 'samples.js': src + '/samples.js', 'app.js': src + '/app.js'
};
// inline every script so jsdom runs them in order
html = html.replace(/<script src="([^"]+)"><\/script>/g, (m, s) => `<script>${fs.readFileSync(map[s], 'utf8').replace(/<\/script/g, '<\\/script')}</script>`);
html = html.replace(/<link[^>]+fonts[^>]+>/g, '');
const vc = new VirtualConsole(); const errors = [];
vc.on('jsdomError', (e) => errors.push(String(e.message || e).slice(0, 300)));
vc.on('error', (e) => errors.push(String(e).slice(0, 300)));
const dom = new JSDOM(html, { runScripts: 'dangerously', pretendToBeVisual: true, virtualConsole: vc,
  beforeParse(w) { w.TextDecoder = TextDecoder; w.TextEncoder = TextEncoder; Object.assign(w, require('stream/web')); w.structuredClone = (v, o) => structuredClone(v, o); w.matchMedia = () => ({ matches: false }); w.Element.prototype.scrollIntoView = () => {}; } });
const w = dom.window, d = w.document;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms = 30000) { const t = Date.now(); while (Date.now() - t < ms) { if (fn()) return true; await wait(100); } return false; }
(async () => {
  await wait(500);
  console.log('libs', !!w.pdfjsLib, !!w.PDFLib, w.eval('typeof A11Y'), w.eval('typeof SAMPLES'), 'errors so far', errors);
  for (const id of ['sampleBad', 'sampleGood']) {
    d.getElementById('result').classList.remove('on');
    d.getElementById(id).click();
    const ok = await until(() => d.getElementById('result').classList.contains('on') || d.getElementById('errorBox').textContent);
    console.log(`\n[${id}] rendered=${ok} score=${d.getElementById('scoreNum').textContent} grade="${d.getElementById('grade').textContent}" meta="${d.getElementById('meta').textContent}"`);
    console.log(' counts:', d.getElementById('counts').textContent.replace(/\s+/g, ' '));
    console.log(' problems:', [...d.querySelectorAll('#problems .check .t')].map((e) => e.textContent).join(' | '));
    console.log(' fix list:', d.getElementById('fixList').children.length, 'items; error box:', JSON.stringify(d.getElementById('errorBox').textContent));
  }
  const S=path.join(__dirname, '../samples/out/') + '/';
  for (const f of ['tagged/report-alt.pdf','scan/scanned.pdf','gen/long-form.pdf','pw/report-alt.pdf','gen/not-a-pdf.pdf']) {
    d.getElementById('result').classList.remove('on'); d.getElementById('errorBox').innerHTML='';
    const inp = d.getElementById('file');
    const file = new w.File([fs.readFileSync(S+f)], f.split('/').pop(), { type: 'application/pdf' });
    Object.defineProperty(inp, 'files', { value: [file], configurable: true });
    inp.dispatchEvent(new w.Event('change'));
    const ok = await until(() => d.getElementById('result').classList.contains('on') || d.getElementById('errorBox').textContent);
    console.log(`\n[${f}] score=${d.getElementById('scoreNum').textContent} grade="${d.getElementById('grade').textContent}" counts="${d.getElementById('counts').textContent.replace(/\s+/g,' ')}" error="${d.getElementById('errorBox').textContent}"`);
    console.log(' problems:', [...d.querySelectorAll('#problems .check .t')].map((e) => e.textContent).join(' | '));
  }
  console.log('errors:', errors);
  process.exit(0);
})();
