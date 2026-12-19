{
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const STATUS = { fail: 'Problem', warn: 'Check', pass: 'Passed', na: 'Not needed', unknown: "Couldn't check" };
  let lastReport = null;
  let busy = false;

  const libsReady = () => !!(window.pdfjsLib && window.PDFLib && typeof A11Y !== 'undefined' && typeof SAMPLES !== 'undefined');

  function showError(msg) {
    $('errorBox').innerHTML = msg ? `<div class="err">${esc(msg)}</div>` : '';
  }

  function setProgress(text, frac) {
    $('statusText').textContent = text;
    $('barFill').style.width = Math.round(Math.max(0, Math.min(1, frac)) * 100) + '%';
  }

  const tick = () => new Promise((r) => setTimeout(r, 0));

  async function run(bytes, name) {
    if (busy) return;
    if (!libsReady()) { showError("The PDF reader didn't load. Check your connection and reload the page."); return; }
    busy = true;
    showError('');
    $('result').classList.remove('on');
    $('status').classList.add('on');
    setProgress(`Opening ${name}…`, 0.02);
    $('status').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'center' });
    await tick();
    try {
      const report = await A11Y.analyzePdf(bytes, {
        pdfjsLib: window.pdfjsLib, PDFLib: window.PDFLib,
        onProgress: async (i, n) => { setProgress(`Reading page ${i} of ${n}…`, i / n); await tick(); }
      });
      $('status').classList.remove('on');
      if (report.error) { if (report.debug) console.warn(report.debug); showError(report.message); return; }
      report.fileName = name;
      lastReport = report;
      render(report);
    } catch (e) {
      $('status').classList.remove('on');
      showError('Something went wrong while reading this PDF. It may be damaged or use features this prototype can\'t read yet.');
      console.error(e);
    } finally { busy = false; }
  }

  function checkCard(c, open) {
    const showMore = c.status === 'fail' || c.status === 'warn';
    return `<details class="check ${c.status}"${open ? ' open' : ''}>
      <summary><span class="dot d-${c.status}" aria-hidden="true"></span><span class="t">${esc(c.label)}</span><span class="tag">${STATUS[c.status]}</span><span class="d">${esc(c.detail)}</span></summary>
      <div class="more"><p><b>Why it matters.</b> ${esc(c.why)}</p>${showMore ? `<p><b>What the fix would do.</b> ${esc(c.fix)}</p>` : ''}</div>
    </details>`;
  }

  function render(r) {
    const by = (s) => r.checks.filter((c) => c.status === s);
    const fails = by('fail'), warns = by('warn'), pass = by('pass'), na = r.checks.filter((c) => c.status === 'na' || c.status === 'unknown');
    const color = r.score >= 90 ? '#3ddc97' : r.score >= 60 ? '#f5a65b' : '#ff7a8a';
    $('scoreNum').textContent = r.score;
    const arc = $('ringArc');
    arc.setAttribute('stroke', color);
    arc.setAttribute('stroke-dasharray', `${(r.score / 100) * 2 * Math.PI * 52} 400`);
    $('grade').textContent = r.grade;
    const bits = [r.fileName, `${r.pages} ${r.pages === 1 ? 'page' : 'pages'}`];
    if (r.pdfua) bits.push('says it follows PDF/UA');
    if (r.encrypted) bits.push('protected file');
    $('meta').textContent = bits.join(' · ');
    $('counts').innerHTML = [
      [fails.length, 'fail', fails.length === 1 ? 'problem' : 'problems'],
      [warns.length, 'warn', warns.length === 1 ? 'thing to check' : 'things to check'],
      [pass.length, 'pass', 'passed']
    ].map(([n, k, w]) => `<span class="chip"><span class="dot d-${k}" aria-hidden="true"></span>${n} ${w}</span>`).join('');

    const issues = fails.concat(warns);
    $('problemsHead').textContent = issues.length ? 'What a screen reader would miss' : 'No common problems found';
    $('problems').innerHTML = issues.length
      ? issues.map((c, i) => checkCard(c, i === 0)).join('')
      : '<p class="note">These automated checks found nothing missing. A person should still check the reading order and the wording of picture descriptions.</p>';
    $('passedHead').textContent = `Passed (${pass.length})`;
    $('passed').innerHTML = pass.map((c) => checkCard(c, false)).join('');
    $('naHead').textContent = `Didn't apply or couldn't check (${na.length})`;
    $('na').innerHTML = na.map((c) => checkCard(c, false)).join('');

    $('fixIntro').textContent = issues.length ? 'The fix would do this for you:' : 'Nothing common to fix. The fix could still add:';
    const items = issues.length ? issues.map((c) => c.fix) : ['A person\'s review of reading order and picture descriptions', 'A full PDF/UA validation report'];
    $('fixList').innerHTML = items.map((t) => `<li>${esc(t)}</li>`).join('');
    $('result').classList.add('on');
    $('grade').setAttribute('tabindex', '-1');
    $('grade').focus({ preventScroll: true });
    $('result').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  }

  function reportText(r) {
    const line = (c) => `- ${STATUS[c.status]}: ${c.label}. ${c.detail}`;
    return [`PDF accessibility check (automated, prototype): ${r.fileName}`,
      `Score ${r.score} of 100, ${r.grade.toLowerCase()}. ${r.pages} page(s).`, '',
      ...r.checks.filter((c) => c.status !== 'na').map(line), '',
      'Automated checks find common problems. They do not show that a file meets ADA, Section 508, WCAG or PDF/UA.'].join('\n');
  }

  async function readFile(file) {
    if (!file) return;
    if (file.size > 100 * 1024 * 1024) { showError('This file is over 100 MB, which is too big for this prototype.'); return; }
    let buf;
    try {
      buf = new Uint8Array(file.arrayBuffer ? await file.arrayBuffer() : await new Promise((res, rej) => {
        const fr = new FileReader(); fr.onload = () => res(fr.result); fr.onerror = () => rej(fr.error); fr.readAsArrayBuffer(file);
      }));
    } catch (e) { showError("This file couldn't be read from your device."); return; }
    run(buf, file.name || 'document.pdf');
  }

  $('file').addEventListener('change', (e) => { readFile(e.target.files[0]); e.target.value = ''; });

  const drop = $('drop');
  ['dragenter', 'dragover'].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', (e) => readFile(e.dataTransfer.files[0]));
  drop.addEventListener('click', (e) => { if (e.target.tagName !== 'INPUT') $('file').click(); });

  const sample = async (kind) => {
    if (!libsReady()) { showError("The PDF reader didn't load. Check your connection and reload the page."); return; }
    const bytes = await SAMPLES[kind](window.PDFLib);
    run(bytes, kind === 'good' ? 'well-made-sample.pdf' : 'broken-sample.pdf');
  };
  $('sampleBad').addEventListener('click', () => sample('bad'));
  $('sampleGood').addEventListener('click', () => sample('good'));

  $('copyBtn').addEventListener('click', async () => {
    if (!lastReport) return;
    const b = $('copyBtn');
    try { await navigator.clipboard.writeText(reportText(lastReport)); b.textContent = 'Copied'; }
    catch (e) { b.textContent = "Couldn't copy"; }
    setTimeout(() => { b.textContent = 'Copy report'; }, 2000);
  });

  const dlg = $('fixDlg');
  $('fixBtn').addEventListener('click', () => { if (dlg.showModal) dlg.showModal(); else dlg.setAttribute('open', ''); });
  $('dlgClose').addEventListener('click', () => { if (dlg.close) dlg.close(); else dlg.removeAttribute('open'); });
}
