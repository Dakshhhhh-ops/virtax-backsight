import { siteData, fetchText, violationsOf, blobText, el, canonical, fmtDetail } from './common.js';
import { run as runPy, onStatus } from './py-client.js';

const statusBox = document.querySelector('[data-py-status]');
const statusText = document.querySelector('[data-py-text]');
const sampleSel = document.querySelector('[data-run-sample]');
const fileIn = document.querySelector('[data-run-file]');
const checkBtn = document.querySelector('[data-run-check]');
const checkOut = document.querySelector('[data-check-out]');
const testsBtn = document.querySelector('[data-run-tests]');
const tlist = document.querySelector('[data-tlist]');
const tcount = document.querySelector('[data-tcount]');
const mutBtn = document.querySelector('[data-run-mutation]');
const mutOut = document.querySelector('[data-mut-out]');
const buttons = [checkBtn, testsBtn, mutBtn];

let site = null, own = null, elapsedTimer = 0;

onStatus((s) => {
  statusBox.dataset.state = s.phase === 'busy' ? 'loading' : s.phase;
  let t = s.text || 'Python runtime not loaded. It loads when you press a Run button.';
  statusText.textContent = t;
  clearInterval(elapsedTimer);
  if (s.phase === 'loading' || s.phase === 'busy') {
    const began = performance.now();
    elapsedTimer = setInterval(() => { statusText.textContent = `${t} ${((performance.now() - began) / 1000).toFixed(0)} s`; }, 1000);
  }
});

function busy(on) { for (const b of buttons) b.disabled = on; }

async function init() {
  site = await siteData();
  for (const s of site.samples) sampleSel.append(el('option', { value: s.id, text: `${s.title} (${s.kind === 'synthetic' ? 'synthetic' : s.kind}) · ${s.records.toLocaleString('en')} records` }));
  const pref = site.samples.find(s => s.id === 'contract-lost-write') || site.samples[0];
  if (pref) sampleSel.value = pref.id;
}

fileIn.addEventListener('change', async () => {
  const list = [...fileIn.files];
  const h = list.find(f => /\.jsonl(\.gz)?$/.test(f.name)) || list.find(f => !f.name.endsWith('.env.json'));
  const e = list.find(f => f.name.endsWith('.env.json'));
  if (!h) return;
  own = { name: h.name, text: await blobText(h), envText: e ? await e.text() : null, envName: e && e.name };
  sampleSel.prepend(el('option', { value: '__own', text: `Your file: ${h.name}${e ? ' + ' + e.name : ''}` }));
  sampleSel.value = '__own';
  fileIn.value = '';
});

checkBtn.addEventListener('click', async () => {
  busy(true);
  checkOut.replaceChildren(el('p', { class: 'dim', text: 'Running…' }));
  try {
    let text, envText, meta = null, label;
    if (sampleSel.value === '__own' && own) { text = own.text; envText = own.envText; label = own.name; }
    else {
      meta = site.samples.find(s => s.id === sampleSel.value);
      [text, envText] = await Promise.all([fetchText(meta.file), meta.env ? fetchText(meta.env) : null]);
      label = meta.title;
    }
    const res = await runPy('check', { jsonl: text, env: envText });
    const v = res.violations;
    const parts = [el('p', { class: v.length ? 'errbox' : 'okbox' }, el('b', { text: v.length ? `${v.length} violation${v.length > 1 ? 's' : ''}` : 'No violations' }),
      ` in ${label}: ${res.records.toLocaleString('en')} records, ${res.clauses} clauses checked, ${res.seconds.toFixed(3)} s in the browser.`)];
    if (v.length) {
      parts.push(el('div', { class: 'tscroll' }, el('table', { class: 'rt' },
        el('thead', {}, el('tr', {}, el('th', { scope: 'col', text: 'Clause' }), el('th', { scope: 'col', text: 'Records' }), el('th', { scope: 'col', text: 'Detail' }))),
        el('tbody', {}, ...v.map(x => el('tr', {}, el('td', {}, el('code', { text: x.clause })), el('td', {}, el('code', { text: x.record_ids.join(', ') })), el('td', { title: x.detail, text: fmtDetail(x.detail) })))))));
    }
    if (meta) {
      const same = canonical(await violationsOf(meta)) === canonical(v);
      parts.push(el('p', { class: same ? 'dim' : 'errbox', text: same ? 'Identical to the verdict computed at build time from the same file.' : 'Differs from the build-time verdict for this file.' }));
      parts.push(el('p', {}, el('a', { href: `viewer.html#s=${meta.id}` }, 'Open this history in the viewer →')));
    } else parts.push(el('p', {}, 'To see it on a timeline, open the same file in the ', el('a', { href: 'viewer.html' }, 'viewer'), '.'));
    checkOut.replaceChildren(...parts);
  } catch (e) {
    checkOut.replaceChildren(el('p', { class: 'errbox', text: e.message }));
  } finally { busy(false); }
});

function testRow(m) {
  const li = el('li', { class: m.outcome }, el('span', { class: 'r-' + m.outcome, text: m.outcome === 'passed' ? 'PASS' : m.outcome === 'failed' ? 'FAIL' : 'SKIP' }), el('span', { text: m.nodeid }));
  if (m.longrepr) li.append(el('pre', { text: m.longrepr }));
  if (m.reason) li.append(el('span', { class: 'dim', style: 'grid-column: 2', text: m.reason }));
  return li;
}

testsBtn.addEventListener('click', async () => {
  const files = [...document.querySelectorAll('[data-test]:checked')].map(i => i.value);
  if (!files.length) { tcount.textContent = 'Choose at least one test file.'; return; }
  busy(true);
  tlist.replaceChildren();
  const n = { passed: 0, failed: 0, skipped: 0, scipy: 0 };
  // SciPy cross-checks are opt-in (about 30 MB); say so instead of a bare skip count
  const skipText = () => [n.skipped - n.scipy ? `${n.skipped - n.scipy} skipped` : '', n.scipy ? `${n.scipy} SciPy cross-checks not loaded (opt-in)` : ''].filter(Boolean);
  const count = () => { tcount.textContent = [`${n.passed} passed`, `${n.failed} failed`, ...skipText()].join(' · '); };
  count();
  const log = [];
  try {
    const skips = new Map();
    const scipy = document.querySelector('[data-scipy]').checked;
    const res = await runPy('tests', { files, pip: site.py.pip, scipy }, (m) => {
      if (m.type === 'test') {
        n[m.outcome] = (n[m.outcome] || 0) + 1;
        if (m.outcome === 'skipped') {
          if (/scipy/i.test(m.reason || '')) n.scipy++;
          // pytest's words for a parametrized test with no cases: here, the liar runs that need the compiled probe
          if (/got empty parameter set/.test(m.reason || '')) m.reason = 'no cases in the browser: they run the compiled probe binary (tests/test_liars_e2e.py), built in CI';
          // one line per skip reason, not one row per skipped parameter set
          const key = (m.nodeid.split('::')[0]) + ' · ' + (m.reason || 'skipped');
          if (!skips.has(key)) { const li = el('li', { class: 'skipped' }, el('span', { class: 'r-skipped', text: 'SKIP' }), el('span', {})); skips.set(key, { li, n: 0 }); tlist.append(li); }
          const g = skips.get(key); g.n++; g.li.lastChild.textContent = `${g.n} × ${key}`;
        } else tlist.append(testRow(m));
        count();
      }
      else if (m.type === 'stdout') log.push(m.text);
    });
    tcount.textContent = [`${n.passed} passed`, `${n.failed} failed`, ...skipText(), `pytest exit ${res.exit}`, `${res.seconds.toFixed(1)} s`].join(' · ');
    if (res.exit !== 0 && !n.failed) tlist.after(el('pre', { text: log.slice(-40).join('\n') }));
  } catch (e) {
    tcount.replaceChildren(el('span', { class: 'errbox', text: e.message }));
  } finally { busy(false); }
});

mutBtn.addEventListener('click', async () => {
  busy(true);
  mutOut.replaceChildren(el('p', { class: 'dim', text: 'Running tests/test_mutation.py. This takes a minute or two.' }));
  try {
    const res = await runPy('mutation', {}, () => {});
    const a = JSON.parse(res.committed), b = JSON.parse(res.produced);
    const same = canonical(a) === canonical(b);
    const k = b.killing, e = b.equivalent;
    mutOut.replaceChildren(
      el('p', { class: res.exit === 0 ? 'okbox' : 'errbox' }, el('b', { text: res.exit === 0 ? 'Passed. ' : 'Failed. ' }),
        `${k.caught_right_clause}/${k.applied} killing-mutant histories caught under the expected clause, ${e.flagged}/${e.applied} equivalent-mutant histories flagged, ${res.seconds.toFixed(1)} s.`),
      el('p', { class: same ? 'okbox' : 'errbox', text: same ? 'The result is identical to results/tables/mutation_score.json in the repository.' : 'The result differs from the repository copy of results/tables/mutation_score.json (the file may be out of date with the checker).' }),
      el('details', {}, el('summary', { text: 'Produced mutation_score.json' }), el('pre', { text: res.produced })));
  } catch (err) {
    mutOut.replaceChildren(el('p', { class: 'errbox', text: err.message }));
  } finally { busy(false); }
});

init().catch(e => { statusText.textContent = `Could not load the site data: ${e.message}`; statusBox.dataset.state = 'error'; });
