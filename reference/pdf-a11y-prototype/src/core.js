/* PDF accessibility checks. Runs in the browser (and in Node for tests).
   analyzePdf(bytes, {pdfjsLib, PDFLib, onProgress}) -> report object.
   Nothing leaves the device: both libraries parse the file in memory. */
const A11Y = (() => {
  const STD = new Set(('Document Part Art Sect Div BlockQuote Caption TOC TOCI Index NonStruct Private ' +
    'P H H1 H2 H3 H4 H5 H6 L LI Lbl LBody Table TR TH TD THead TBody TFoot Span Quote Note Reference ' +
    'BibEntry Code Link Annot Ruby RB RT RP Warichu WT WP Figure Formula Form ' +
    'DocumentFragment Aside Title FENote Sub Em Strong Artifact').split(' '));
  const PAGE_SCAN_LIMIT = 150;
  const NODE_LIMIT = 200000;

  // Plain-language copy for every check: what it is, why it matters, what the fix would do.
  const COPY = {
    tagged: {
      label: 'The PDF has tags',
      why: 'Tags are hidden labels that tell a screen reader what each part of the page is: a heading, a paragraph, a list, a table or a picture. Without them the reader gets one long stream of text in whatever order the file happens to store it.',
      fix: 'Detect the layout of every page, decide the reading order and add a full set of tags.'
    },
    text: {
      label: 'Pages have real text, not only pictures of text',
      why: 'A scanned page is a photo. A screen reader sees a picture and reads nothing, so the whole page is silent.',
      fix: 'Run text recognition (OCR) on scanned pages and add an invisible text layer that matches the words on the page.'
    },
    unicode: {
      label: 'The text reads as real letters',
      why: 'Some PDFs draw letters with fonts that have no map back to real characters. It looks fine on screen but a screen reader reads out nonsense or nothing.',
      fix: 'Rebuild the character map for the affected fonts, or replace that text with recognised text.'
    },
    title: {
      label: 'The document has a title',
      why: 'The title is the first thing a screen reader announces. Without one, people hear a file name like "scan_0042_final_v3.pdf".',
      fix: 'Write a short, meaningful title from the first heading and the content.'
    },
    displayTitle: {
      label: 'The title is shown instead of the file name',
      why: 'Even with a title set, PDF viewers show the file name unless the file asks them to show the title.',
      fix: 'Turn on the setting that tells viewers to show the document title.'
    },
    lang: {
      label: 'The document language is set',
      why: 'The language tells the screen reader which voice and pronunciation to use. Without it, an English reader may read Spanish text with English sounds, or the other way round.',
      fix: 'Detect the main language and set it on the document (and on passages in other languages).'
    },
    alt: {
      label: 'Pictures have text descriptions',
      why: 'A blind reader can\'t see a chart, photo or diagram. The description (alt text) is what gets read out instead, for example "Bar chart: visits doubled from 2023 to 2026".',
      fix: 'Draft a description for every meaningful picture with AI, mark purely decorative ones so they are skipped, and let a person approve the wording.'
    },
    headings: {
      label: 'Headings are tagged',
      why: 'Screen reader users jump from heading to heading to find their way, like skimming bold titles. If headings are only big bold text, there is nothing to jump to.',
      fix: 'Find the headings by their size and position and tag them as heading levels 1 to 6.'
    },
    headingOrder: {
      label: 'Heading levels go in order',
      why: 'Jumping from a level 1 heading straight to level 3 makes people think they missed a section.',
      fix: 'Renumber heading levels so each section sits one level below its parent.'
    },
    roles: {
      label: 'Tags use standard names',
      why: 'Screen readers only understand the standard tag names. Custom names must be mapped to a standard one, or the reader treats that content as plain text.',
      fix: 'Map every custom tag to the nearest standard tag.'
    },
    tables: {
      label: 'Tables have header cells',
      why: 'Header cells let a screen reader say "Hours: 9 AM to 8 PM" instead of reading a grid of loose values.',
      fix: 'Mark the header row or column of each table and link data cells to their headers.'
    },
    bookmarks: {
      label: 'Long documents have bookmarks',
      why: 'In a long document, bookmarks are the table of contents a screen reader user can open and jump through.',
      fix: 'Build bookmarks from the heading structure.'
    },
    tabOrder: {
      label: 'Links and fields follow the reading order',
      why: 'When someone presses Tab, links and form fields should be visited in the same order the page is read.',
      fix: 'Set every page with links or fields to follow the document structure.'
    },
    formFields: {
      label: 'Form fields have descriptions',
      why: 'Each fillable field needs a short description, such as "Your date of birth", so the reader knows what to type.',
      fix: 'Write a description for each field from its nearby label.'
    }
  };

  // Weights used for the score. Must-haves weigh more.
  const WEIGHT = { tagged: 25, text: 20, unicode: 5, title: 8, displayTitle: 4, lang: 10, alt: 15,
    headings: 6, headingOrder: 3, roles: 2, tables: 3, bookmarks: 3, tabOrder: 2, formFields: 4 };

  function decode(o) {
    if (!o) return '';
    try { if (typeof o.decodeText === 'function') return o.decodeText(); } catch (e) { /* fall through */ }
    try { return String(o.asString ? o.asString() : o); } catch (e) { return ''; }
  }

  async function structureFromPdfLib(bytes, PDFLib) {
    const { PDFDocument, PDFName, PDFDict, PDFArray, PDFRef, PDFNumber } = PDFLib;
    const doc = await PDFDocument.load(bytes, { ignoreEncryption: true, updateMetadata: false, throwOnInvalidObject: false });
    const ctx = doc.context;
    const cat = doc.catalog;
    const N = (s) => PDFName.of(s);
    const look = (o) => { try { return o instanceof PDFRef ? ctx.lookup(o) : o; } catch (e) { return undefined; } };
    const get = (d, k) => (d instanceof PDFDict ? look(d.get(N(k))) : undefined);
    const encrypted = !!doc.isEncrypted;

    const markInfo = get(cat, 'MarkInfo');
    const marked = String(get(markInfo, 'Marked')) === 'true';
    const root = get(cat, 'StructTreeRoot');
    const hasRoot = root instanceof PDFDict;
    const langObj = get(cat, 'Lang');
    const lang = langObj ? (encrypted ? '(protected)' : decode(langObj).trim()) : '';
    const vp = get(cat, 'ViewerPreferences');
    const displayDocTitle = String(get(vp, 'DisplayDocTitle')) === 'true';
    const outlines = get(cat, 'Outlines');
    const hasOutline = outlines instanceof PDFDict && !!outlines.get(N('First'));
    let infoTitle = '';
    try { infoTitle = encrypted ? '' : (doc.getTitle() || ''); } catch (e) { /* ignore */ }

    // Role map
    const roleMap = {};
    const rm = get(root, 'RoleMap');
    if (rm instanceof PDFDict) {
      for (const [k, v] of rm.entries()) { const t = look(v); if (t) roleMap[decode(k)] = decode(t); }
    }
    const toStd = (r) => { let x = r, i = 0; while (!STD.has(x) && roleMap[x] && i++ < 10) x = roleMap[x]; return x; };

    // Walk the structure tree in reading order.
    const roles = {}; const customUnmapped = new Set(); const headings = [];
    let figures = 0, figuresNoAlt = 0, formulas = 0, formulasNoAlt = 0, tables = 0, th = 0, nodes = 0, truncated = false;
    const tablesWithoutTH = { count: 0 };
    if (hasRoot) {
      const seen = new Set();
      const stack = [{ k: root.get(N('K')), table: null }];
      const tableStack = [];
      while (stack.length) {
        const item = stack.pop();
        if (item.endTable) { if (item.endTable.th === 0) tablesWithoutTH.count++; continue; }
        let o = item.k;
        if (o instanceof PDFRef) { const key = o.toString(); if (seen.has(key)) continue; seen.add(key); o = look(o); }
        if (!o || o instanceof PDFNumber) continue;
        if (o instanceof PDFArray) {
          const arr = o.asArray();
          for (let i = arr.length - 1; i >= 0; i--) stack.push({ k: arr[i], table: item.table });
          continue;
        }
        if (!(o instanceof PDFDict)) continue;
        const S = o.get(N('S'));
        if (!S) continue; // marked-content or object reference, not an element
        if (++nodes > NODE_LIMIT) { truncated = true; break; }
        const raw = decode(S);
        const std = toStd(raw);
        if (!STD.has(std)) customUnmapped.add(raw);
        roles[std] = (roles[std] || 0) + 1;
        const hasText = (k) => { const v = get(o, k); return !!v && (encrypted || decode(v).trim().length > 0); };
        if (std === 'Figure') { figures++; if (!hasText('Alt') && !hasText('ActualText')) figuresNoAlt++; }
        if (std === 'Formula') { formulas++; if (!hasText('Alt') && !hasText('ActualText')) formulasNoAlt++; }
        const m = /^H([1-6])$/.exec(std);
        if (m) headings.push(+m[1]); else if (std === 'H') headings.push(0);
        let table = item.table;
        if (std === 'Table') { tables++; table = { th: 0 }; stack.push({ endTable: table }); }
        if (std === 'TH') { th++; if (table) table.th++; }
        stack.push({ k: o.get(N('K')), table });
      }
    }

    // Pages: annotations and tab order
    let pagesWithAnnots = 0, pagesAnnotsNoTabs = 0;
    const pages = doc.getPages();
    for (const p of pages) {
      const annots = look(p.node.get(N('Annots')));
      if (!(annots instanceof PDFArray)) continue;
      const real = annots.asArray().map(look).filter((a) => a instanceof PDFDict && decode(a.get(N('Subtype'))) !== 'Popup');
      if (!real.length) continue;
      pagesWithAnnots++;
      if (decode(look(p.node.get(N('Tabs')))) !== 'S') pagesAnnotsNoTabs++;
    }

    // Form fields (raw walk, independent of pdf-lib's form helpers)
    let fields = 0, fieldsNoTU = 0;
    const acro = get(cat, 'AcroForm');
    const fseen = new Set();
    const walkField = (ref, inheritedTU, depth) => {
      if (depth > 20) return;
      if (ref instanceof PDFRef) { const k = ref.toString(); if (fseen.has(k)) return; fseen.add(k); }
      const f = look(ref);
      if (!(f instanceof PDFDict)) return;
      const tu = !!get(f, 'TU') || inheritedTU;
      const kids = get(f, 'Kids');
      const kidFields = kids instanceof PDFArray ? kids.asArray().filter((k) => { const d = look(k); return d instanceof PDFDict && (d.get(N('T')) || d.get(N('Kids'))); }) : [];
      if (kidFields.length) { kidFields.forEach((k) => walkField(k, tu, depth + 1)); return; }
      const ft = decode(get(f, 'FT'));
      if (ft === 'Btn') { const ff = get(f, 'Ff'); const flags = ff ? ff.asNumber() : 0; if (flags & (1 << 16)) return; } // skip push buttons
      fields++; if (!tu) fieldsNoTU++;
    };
    const flist = get(acro, 'Fields');
    if (flist instanceof PDFArray) flist.asArray().forEach((r) => walkField(r, false, 0));

    return { encrypted, marked, hasRoot, lang, displayDocTitle, hasOutline, infoTitle, roles,
      customUnmapped: [...customUnmapped], headings, figures, figuresNoAlt, formulas, formulasNoAlt, tables,
      tablesWithoutTH: tablesWithoutTH.count, th, nodes, truncated, pagesWithAnnots, pagesAnnotsNoTabs,
      fields, fieldsNoTU, pageCount: pages.length };
  }

  async function contentFromPdfjs(bytes, pdfjsLib, onProgress) {
    const task = pdfjsLib.getDocument({ data: bytes, isEvalSupported: false, disableFontFace: true,
      useSystemFonts: false, stopAtErrors: false, verbosity: 0 });
    const pdf = await task.promise;
    const OPS = pdfjsLib.OPS;
    const imgOps = new Set(['paintImageXObject', 'paintInlineImageXObject', 'paintImageMaskXObject',
      'paintImageXObjectRepeat', 'paintInlineImageXObjectGroup', 'paintImageMaskXObjectGroup',
      'paintImageMaskXObjectRepeat', 'paintJpegXObject', 'paintSolidColorImageMask']
      .map((n) => OPS[n]).filter((v) => v !== undefined));
    let title = '', pdfua = '', producer = '', markInfo = null;
    try {
      const md = await pdf.getMetadata();
      const xmpTitle = md.metadata && md.metadata.get('dc:title');
      title = String(xmpTitle || (md.info && md.info.Title) || '');
      if (title.charCodeAt(0) === 0xFE && title.charCodeAt(1) === 0xFF) { // undecoded UTF-16BE (seen with some text decoders)
        let t = ''; for (let i = 2; i + 1 < title.length; i += 2) t += String.fromCharCode((title.charCodeAt(i) << 8) | title.charCodeAt(i + 1));
        title = t;
      }
      title = title.replace(/\u0000/g, '').trim();
      pdfua = String((md.metadata && md.metadata.get('pdfuaid:part')) || '');
      producer = String((md.info && md.info.Producer) || '');
    } catch (e) { /* no metadata */ }
    try { markInfo = await pdf.getMarkInfo(); } catch (e) { /* older files */ }
    const total = pdf.numPages;
    const scanCount = Math.min(total, PAGE_SCAN_LIMIT);
    let chars = 0, badChars = 0, imagePages = 0, imageOnlyPages = 0, emptyPages = 0, images = 0;
    const imageOnlyList = [];
    for (let i = 1; i <= scanCount; i++) {
      const page = await pdf.getPage(i);
      const tc = await page.getTextContent();
      let c = 0;
      for (const it of tc.items) {
        const s = (it.str || '').replace(/\s+/g, '');
        c += s.length;
        for (const ch of s) {
          const cp = ch.codePointAt(0);
          // Symbol-font bullets (U+F020-F0FF) are common and harmless; other private-use or replacement characters are not.
          if (((cp >= 0xE000 && cp <= 0xF8FF) && !(cp >= 0xF020 && cp <= 0xF0FF)) || cp === 0xFFFD || cp < 0x20) badChars++;
        }
      }
      chars += c;
      const ops = await page.getOperatorList();
      let pi = 0;
      for (const fn of ops.fnArray) if (imgOps.has(fn)) pi++;
      images += pi;
      if (pi) imagePages++;
      if (c < 20 && pi) { imageOnlyPages++; if (imageOnlyList.length < 12) imageOnlyList.push(i); }
      if (c < 20 && !pi) emptyPages++;
      page.cleanup();
      if (onProgress) await onProgress(i, scanCount);
    }
    await pdf.destroy();
    return { title, pdfua, producer, markInfo, total, scanCount, chars, badChars, imagePages, imageOnlyPages,
      imageOnlyList, emptyPages, images };
  }

  const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + 's')}`;

  function buildChecks(s, c) {
    const out = [];
    const add = (id, status, detail) => out.push(Object.assign({ id, status, detail, weight: WEIGHT[id] }, COPY[id]));
    const tagged = s ? s.marked && s.hasRoot : !!(c.markInfo && c.markInfo.Marked);
    const unknown = !s;

    // Tagged
    if (unknown) add('tagged', tagged ? 'pass' : 'unknown', tagged ? 'The file says it is tagged. The tag tree could not be read in detail.' : 'The structure of this file could not be read.');
    else if (s.marked && s.hasRoot) add('tagged', 'pass', `Found a tag tree with ${plural(s.nodes, 'tag')}${s.truncated ? ' (stopped counting at 200,000)' : ''}.`);
    else if (s.hasRoot) add('tagged', 'warn', 'A tag tree exists, but the file does not declare itself as tagged, so some readers ignore it.');
    else add('tagged', 'fail', 'No tags found. A screen reader has to guess the order and meaning of everything.');

    // Text layer
    const scanNote = c.scanCount < c.total ? ` (checked the first ${c.scanCount} of ${c.total} pages)` : '';
    const textPages = c.scanCount - c.imageOnlyPages - c.emptyPages;
    if (c.imageOnlyPages && textPages <= 0) add('text', 'fail', `Every page is a picture with no readable text${scanNote}. This looks like a scan.`);
    else if (c.imageOnlyPages) add('text', 'fail', `${plural(c.imageOnlyPages, 'page')} ${c.imageOnlyPages === 1 ? 'is' : 'are'} only a picture: page ${c.imageOnlyList.join(', ')}${c.imageOnlyPages > c.imageOnlyList.length ? ' and more' : ''}${scanNote}.`);
    else if (c.chars === 0) add('text', 'fail', 'No readable text was found on any page.');
    else add('text', 'pass', `Readable text found on every page that has content${scanNote}.`);

    // Unicode
    if (c.chars < 20) add('unicode', 'na', 'No text to check.');
    else {
      const r = c.badChars / c.chars;
      if (r > 0.05) add('unicode', 'fail', `About ${Math.round(r * 100)}% of the characters don't map to real letters.`);
      else if (r > 0.02) add('unicode', 'warn', `${plural(c.badChars, 'character')} don't map to real letters, often symbols or icons.`);
      else add('unicode', 'pass', c.badChars ? `The text maps to real characters, apart from ${plural(c.badChars, 'symbol')}.` : 'The text maps to real characters.');
    }

    // Title
    const title = c.title || (s && s.infoTitle) || '';
    const fileLike = /\.(pdf|docx?|pptx?|xlsx?|indd|tmp)$/i.test(title) || (/^[\w.-]+$/.test(title) && /[_.]/.test(title));
    if (title && fileLike) add('title', 'warn', `The title looks like a file name: "${title.slice(0, 90)}"`);
    else if (title) add('title', 'pass', `Title: "${title.length > 90 ? title.slice(0, 90) + '…' : title}"`);
    else add('title', 'fail', 'No title set. Readers will announce the file name instead.');
    if (unknown) add('displayTitle', 'unknown', 'Could not read the viewer settings.');
    else if (!title) add('displayTitle', 'fail', 'There is no title to show.');
    else add('displayTitle', s.displayDocTitle ? 'pass' : 'fail', s.displayDocTitle ? 'Viewers are told to show the title.' : 'Viewers will show the file name, not the title.');

    // Language
    if (unknown) add('lang', 'unknown', 'Could not read the document language.');
    else if (s.lang) add('lang', 'pass', s.lang === '(protected)' ? 'A language is set (the file is protected, so its value can\'t be shown).' : `Language: ${s.lang}`);
    else add('lang', 'fail', 'No document language set.');

    // Pictures
    if (unknown) add('alt', c.images ? 'unknown' : 'na', c.images ? 'Could not read picture descriptions.' : 'No pictures found.');
    else if (!tagged) {
      if (c.images) add('alt', 'fail', `${plural(c.images, 'picture')} found, and none can have a description because the file has no tags.`);
      else add('alt', 'na', 'No pictures found.');
    } else {
      const missing = s.figuresNoAlt + s.formulasNoAlt;
      const total = s.figures + s.formulas;
      const what = s.formulas ? 'tagged pictures and formulas' : 'tagged pictures';
      if (missing && total === 1) add('alt', 'fail', `The ${s.formulas ? 'tagged formula' : 'tagged picture'} has no description.`);
      else if (missing) add('alt', 'fail', `${missing} of ${total} ${what} ${missing === 1 ? 'has' : 'have'} no description.`);
      else if (total === 1) add('alt', 'pass', `The ${s.formulas ? 'tagged formula' : 'tagged picture'} has a description.`);
      else if (total) add('alt', 'pass', `All ${total} ${what} have descriptions.`);
      else if (c.images) add('alt', 'warn', `${plural(c.images, 'picture')} drawn on the pages, but none is tagged as a figure. That is fine if they are all decorative.`);
      else add('alt', 'na', 'No pictures found.');
    }

    // Headings
    if (unknown) add('headings', 'unknown', 'Could not read the headings.');
    else if (!tagged) add('headings', 'fail', 'No tags, so there are no headings to jump between.');
    else if (s.headings.length) add('headings', 'pass', `Found ${plural(s.headings.length, 'heading')}.`);
    else add('headings', c.total > 1 ? 'fail' : 'warn', 'The tags contain no headings.');

    // Heading order
    const lv = s ? s.headings.filter((h) => h > 0) : [];
    if (lv.length < 2) add('headingOrder', 'na', 'Fewer than two numbered headings.');
    else {
      let prev = lv[0] - 1, skips = 0, example = '';
      for (const h of lv) { if (h > prev + 1) { skips++; if (!example) example = `H${prev} to H${h}`; } prev = h; }
      add('headingOrder', skips ? 'warn' : 'pass', skips ? `${plural(skips, 'jump')} in heading level, for example ${example}.` : 'Heading levels go in order.');
    }

    // Custom roles
    if (!s || !tagged) add('roles', 'na', 'No tags to check.');
    else if (s.customUnmapped.length) add('roles', 'fail', `Unmapped tag names: ${s.customUnmapped.slice(0, 6).join(', ')}${s.customUnmapped.length > 6 ? '…' : ''}.`);
    else add('roles', 'pass', 'Every tag is a standard tag or mapped to one.');

    // Tables
    if (!s || !tagged || !s.tables) add('tables', 'na', tagged ? 'No tagged tables.' : 'Tables can\'t be found without tags.');
    else if (s.tablesWithoutTH) add('tables', 'fail', `${s.tablesWithoutTH} of ${plural(s.tables, 'table')} ${s.tablesWithoutTH === 1 ? 'has' : 'have'} no header cells.`);
    else add('tables', 'pass', `${plural(s.tables, 'table')}, all with header cells.`);

    // Bookmarks
    if (!s) add('bookmarks', 'unknown', 'Could not read bookmarks.');
    else if (c.total > 20) add('bookmarks', s.hasOutline ? 'pass' : 'fail', s.hasOutline ? 'Bookmarks are present.' : `No bookmarks in a ${c.total}-page document.`);
    else add('bookmarks', 'na', s.hasOutline ? 'Bookmarks are present (not required for short files).' : `Not needed for a ${plural(c.total, 'page')} document.`);

    // Tab order
    if (!s || !s.pagesWithAnnots) add('tabOrder', 'na', 'No links or form fields on the pages.');
    else add('tabOrder', s.pagesAnnotsNoTabs ? 'fail' : 'pass', s.pagesAnnotsNoTabs ? `${s.pagesAnnotsNoTabs} of ${plural(s.pagesWithAnnots, 'page')} with links or fields ${s.pagesAnnotsNoTabs === 1 ? 'does' : 'do'} not follow the reading order.` : 'Pages with links or fields follow the reading order.');

    // Form fields
    if (!s || !s.fields) add('formFields', 'na', 'No fillable form fields.');
    else add('formFields', s.fieldsNoTU ? 'fail' : 'pass', s.fieldsNoTU ? `${s.fieldsNoTU} of ${plural(s.fields, 'field')} ${s.fieldsNoTU === 1 ? 'has' : 'have'} no description.` : `All ${plural(s.fields, 'field')} have descriptions.`);

    return out;
  }

  function score(checks) {
    let got = 0, max = 0;
    for (const ch of checks) {
      if (ch.status === 'na' || ch.status === 'unknown') continue;
      max += ch.weight;
      got += ch.status === 'pass' ? ch.weight : ch.status === 'warn' ? ch.weight / 2 : 0;
    }
    let pct = max ? Math.round((got / max) * 100) : 0;
    // A file a screen reader can't use at all never scores well.
    const hard = checks.find((x) => (x.id === 'tagged' || x.id === 'text') && x.status === 'fail');
    if (hard) pct = Math.min(pct, 49);
    const grade = pct >= 90 ? 'Few common problems found' : pct >= 60 ? 'Some problems found' : 'Serious problems found';
    return { pct, grade };
  }

  async function analyzePdf(bytes, { pdfjsLib, PDFLib, onProgress } = {}) {
    const copy = (b) => (b instanceof Uint8Array ? b.slice() : new Uint8Array(b));
    let content;
    try {
      content = await contentFromPdfjs(copy(bytes), pdfjsLib, onProgress);
    } catch (e) {
      const name = e && e.name;
      if (name === 'PasswordException') return { error: 'password', message: 'This PDF needs a password to open. A screen reader can\'t open it either until the password is removed.' };
      return { error: 'unreadable', message: 'This file could not be opened as a PDF. It may be damaged or not a PDF.', debug: String(e && (e.stack || e.message) || e) };
    }
    let struct = null, structError = '';
    try { struct = await structureFromPdfLib(copy(bytes), PDFLib); } catch (e) { structError = String(e && e.message || e); }
    const checks = buildChecks(struct, content);
    const sc = score(checks);
    return {
      pages: content.total, scanned: content.scanCount, images: content.images,
      producer: content.producer, pdfua: content.pdfua, encrypted: !!(struct && struct.encrypted),
      structError, checks, score: sc.pct, grade: sc.grade, struct, content
    };
  }

  return { analyzePdf, COPY, WEIGHT };
})();
if (typeof module !== 'undefined') module.exports = A11Y;
