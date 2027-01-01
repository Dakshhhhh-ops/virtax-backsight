import { siteData, fetchText, blobText, el, canonical, fmtDetail, reducedMotion } from './common.js';
import { Timeline, buildModel, parseJSONL, shortId, fmtT, fmtSpan, SOURCES } from './timeline.js';
import { run as runPy, onStatus } from './py-client.js';

const root = document.querySelector('[data-viewer]');
const $ = (s) => root.querySelector(s);
const stage = $('[data-stage]'), canvas = $('[data-canvas]'), over = $('[data-over]'), tip = $('[data-tip]');
const sel = $('[data-sample]'), fileIn = $('[data-file]'), descEl = $('[data-desc]'), kindEl = $('[data-kind]');
const verdictEl = $('[data-verdict]'), inspEl = $('[data-inspect]'), treeEl = $('[data-tree]'), filtEl = $('[data-filters]');
const searchEl = $('[data-search]'), tableBtn = $('[data-view-table]'), tableEl = $('[data-table]'), announce = $('[data-announce]');
const drop = $('[data-drop]');

const tl = new Timeline(canvas);
let site = null, cur = null; // cur = {meta, records, env, violations, verdictSource, text, envText}
let laneIdx = 0;

const SRC_LABEL = { driver: 'driver ops', event: 'virtax events', moving: 'Moving steps', probe: 'probe records', nemesis: 'nemesis faults', harness: 'harness markers' };

function hashParams() { return new URLSearchParams(location.hash.slice(1)); }
function writeHash() {
  if (!cur) return;
  const p = new URLSearchParams();
  if (cur.meta.id) p.set('s', cur.meta.id);
  if (tl.selected) p.set('r', tl.selected);
  if (tl.focusViol != null) p.set('x', String(tl.focusViol));
  const m = tl.model;
  if (m) p.set('v', `${(tl.v0 - m.t0).toFixed(6)},${(tl.v1 - m.t0).toFixed(6)}`);
  history.replaceState(null, '', '#' + p.toString());
}
let hashTimer = 0;
const writeHashSoon = () => { clearTimeout(hashTimer); hashTimer = setTimeout(writeHash, 250); };

// ---------------------------------------------------------------------------------------------------------
async function init() {
  try { site = await siteData(); } catch (e) { verdictEl.replaceChildren(el('p', { class: 'errbox', text: `Could not load the site data: ${e.message}` })); return; }
  const groups = {};
  for (const s of site.samples) (groups[s.group] = groups[s.group] || []).push(s);
  const order = ['Campaign trials', 'Quick-stage trials', 'Real runner records', 'Liar self-tests', 'Synthetic'];
  for (const g of Object.keys(groups).sort((a, b) => order.indexOf(a) - order.indexOf(b))) {
    const og = el('optgroup', { label: g === 'Synthetic' ? 'Synthetic (made by the repository\'s test builders)' : g === 'Liar self-tests' ? 'Liar self-tests (real probe binary, stand-in host)' : g });
    // narrow screens: the title only (the description under the bar gives the record count)
    const narrow = matchMedia('(max-width: 500px)').matches;
    for (const s of groups[g]) og.append(el('option', { value: s.id, text: narrow ? s.title : `${s.title} · ${s.records.toLocaleString('en')} records` }));
    sel.append(og);
  }
  if (!groups['Campaign trials']) {
    sel.append(el('optgroup', { label: 'Campaign trials: none committed under results/raw/ yet' }));
  }
  const hp = hashParams();
  let id = hp.get('s');
  const clause = hp.get('clause');
  if (!id && clause) id = (site.samples.find(s => s.violations.some(v => v.clause === clause)) || {}).id;
  if (!id || !site.samples.find(s => s.id === id)) id = (site.samples.filter(s => (s.kind === 'campaign' || s.kind === 'smoke') && s.violations.length).sort((a, b) => a.bytes - b.bytes)[0] || site.samples.find(s => s.id === 'contract-lost-write') || site.samples.find(s => s.violations.length) || site.samples[0] || {}).id;
  if (!id) { verdictEl.replaceChildren(el('p', { text: 'No histories were built.' })); return; }
  sel.value = id;
  await loadSample(id, hp, clause);
}

async function loadSample(id, hp = new URLSearchParams(), clause = null) {
  const meta = site.samples.find(s => s.id === id);
  setBusy(`Loading ${meta.title} (${meta.records.toLocaleString('en')} records, ${(meta.bytes / 2 ** 20).toFixed(1)} MB)…`);
  try {
    const [text, envText] = await Promise.all([fetchText(meta.file), meta.env ? fetchText(meta.env) : Promise.resolve(null)]);
    const records = parseJSONL(text);
    const env = envText ? JSON.parse(envText) : {};
    show({ meta, records, env, violations: meta.violations, verdictSource: 'build', text, envText }, hp, clause);
  } catch (e) {
    verdictEl.replaceChildren(el('p', { class: 'errbox', text: `Could not load ${meta.file}: ${e.message}` }));
    say(`Could not load ${meta.title}: ${e.message}`);
  }
}

function setBusy(t) { descEl.textContent = t; }

function show(c, hp = new URLSearchParams(), clause = null) {
  cur = c;
  const model = buildModel(c.records, c.env, c.violations || []);
  tl.hidden.clear();
  tl.setModel(model);
  tl.resize();
  const m = c.meta;
  kindEl.replaceChildren(el('span', { class: 'chip ' + (m.kind === 'real' || m.kind === 'campaign' || m.kind === 'smoke' ? 'chip-live' : 'chip-none'), text: m.kind === 'synthetic' ? 'SYNTHETIC' : m.kind === 'real' ? 'REAL RUNNER' : m.kind === 'campaign' ? 'CAMPAIGN TRIAL' : m.kind === 'smoke' ? 'SMOKE TRIAL' : m.kind === 'liar' ? 'SELF-TEST' : 'YOUR FILE' }));
  descEl.replaceChildren(...describe(m, model));
  clampDesc();
  buildFilters(model);
  buildTree(model);
  renderVerdict(clause);
  // permalink state
  const v = hp.get('v');
  if (v) { const [a, b] = v.split(',').map(Number); if (isFinite(a) && isFinite(b) && b > a) tl.setWindow(model.t0 + a, model.t0 + b); }
  const x = hp.get('x');
  if (x != null && model.violations[+x]) focusViolation(+x, !v);
  const r = hp.get('r');
  if (r && model.byId.has(r)) select(r, !v && x == null);
  if (!tableEl.hidden) renderTable();
  drawOver();
  writeHash();
}

const moreBtn = el('button', { type: 'button', class: 'act', 'aria-expanded': 'false', onclick: () => {
  const open = descEl.classList.toggle('clamp'); moreBtn.textContent = open ? '[ More ]' : '[ Less ]'; moreBtn.setAttribute('aria-expanded', String(!open));
  tl.resize(); drawOver();
} }, '[ More ]');
const moreRow = el('p', { class: 'vw-desc-more', hidden: true }, moreBtn);
descEl.parentElement.append(moreRow);
function clampDesc() {
  descEl.classList.add('clamp'); moreBtn.textContent = '[ More ]'; moreBtn.setAttribute('aria-expanded', 'false');
  requestAnimationFrame(() => { moreRow.hidden = descEl.scrollHeight <= descEl.clientHeight + 2; });
}

function describe(m, model) {
  const bits = [];
  if (m.description) bits.push(m.description + ' ');
  const src = m.source ? (m.source.startsWith('trial.yml') ? el('span', {}, m.source) : el('a', { href: `${site.repo}/blob/${site.branch}/${m.source.split(':')[0]}` }, el('code', { text: m.source }))) : null;
  if (src) bits.push('Source: ', src, '. ');
  if (m.run) bits.push(el('a', { href: `${site.repo}/actions/runs/${m.run}` }, `Run ${m.run}`), '. ');
  bits.push(`${model.recs.length.toLocaleString('en')} records, ${model.machines.length} machine${model.machines.length === 1 ? '' : 's'}, ${fmtSpan(model.t1 - model.t0)} span.`);
  if (m.harness_error) bits.push(' ', el('b', { text: 'Harness error: ' }), m.harness_error.trim().split('\n').pop());
  return bits;
}

// ---------------------------------------------------------------------------------------------------------
function buildFilters(model) {
  filtEl.replaceChildren();
  for (const s of SOURCES) {
    const n = model.counts[s] || 0;
    if (!n) continue;
    const cb = el('input', { type: 'checkbox', checked: true, onchange: () => { cb.checked ? tl.hidden.delete(s) : tl.hidden.add(s); relayout(); } });
    filtEl.append(el('label', {}, cb, el('span', { class: 'sw', style: `background:var(--s-${s})` }), SRC_LABEL[s], el('span', { class: 'cnt', text: n.toLocaleString('en') })));
    if (s === 'probe') {
      for (const [k, kn] of Object.entries(model.kinds).sort((a, b) => b[1] - a[1])) {
        const kb = el('input', { type: 'checkbox', checked: true, onchange: () => { kb.checked ? tl.hidden.delete('k:' + k) : tl.hidden.add('k:' + k); relayout(); } });
        filtEl.append(el('label', { class: 'sub' }, kb, el('code', { text: k }), el('span', { class: 'cnt', text: kn.toLocaleString('en') })));
      }
    }
  }
}

function relayout() { tl.layout(); tl.draw(); drawOver(); if (!tableEl.hidden) renderTable(); }

function buildTree(model) {
  treeEl.replaceChildren();
  const kids = {};
  const roots = [];
  for (const L of model.lineages) {
    const p = model.parent[L];
    if (p && model.lineages.includes(p)) (kids[p] = kids[p] || []).push(L); else roots.push(L);
  }
  const machinesOf = L => model.machines.filter(M => M.lineage === L);
  const node = (L) => {
    const v = model.via[L];
    const li = el('li', {}, el('span', { class: 'lin', text: L }), v ? el('span', { class: 'via', title: `${v.op}${v.point ? ' ' + v.point : ''}`, text: `${v.op}${v.point ? ' ' + shortId(v.point) : ''}` }) : null);
    for (const M of machinesOf(L)) li.append(el('button', { type: 'button', title: M.id, 'data-m': M.id, onclick: () => goMachine(M.id) }, shortId(M.id)));
    if (kids[L]) li.append(el('ul', {}, ...kids[L].sort().map(node)));
    return li;
  };
  const orphans = model.machines.filter(M => !M.lineage);
  if (!roots.length && !orphans.length) { treeEl.append(el('p', { class: 'empty', text: 'No machines in this history.' })); return; }
  const ul = el('ul', {}, ...roots.sort().map(node));
  if (orphans.length) ul.append(el('li', {}, el('span', { class: 'lin', text: 'no lineage' }), ...orphans.map(M => el('button', { type: 'button', title: M.id, onclick: () => goMachine(M.id) }, shortId(M.id)))));
  treeEl.append(ul);
}

function goMachine(m) {
  const row = tl.rows.find(r => r.lane.machine === m);
  if (row) { tl.scrollY = row.y; tl.clampScroll(); tl.draw(); }
  treeEl.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.title === m));
  const first = tl.rows.find(r => r.lane.machine === m && r.lane.kind !== 'group');
  if (first) laneIdx = tl.rows.indexOf(first);
  stage.focus({ preventScroll: true });
}

// ---------------------------------------------------------------------------------------------------------
function renderVerdict(clause) {
  const vs = cur.violations;
  const parts = [];
  if (clause && site.clauses[clause]) parts.push(stmt(clause, null, true));
  if (vs == null) {
    parts.push(el('p', { text: 'Not checked yet.' }));
  } else if (!vs.length) {
    parts.push(el('p', { class: 'verdict-ok' }, el('b', { text: 'No violations. ' }), `The checker found every clause it could judge satisfied.`));
  } else {
    const byClause = {};
    vs.forEach(v => byClause[v.clause] = (byClause[v.clause] || 0) + 1);
    parts.push(el('p', {}, el('b', { text: `${vs.length} violation${vs.length > 1 ? 's' : ''}` }), ': ' + Object.entries(byClause).map(([c, n]) => `${c} ×${n}`).join(', ')));
    parts.push(el('ul', { class: 'vlist' }, ...vs.map((v, i) => el('li', {}, el('button', { type: 'button', 'aria-pressed': String(tl.focusViol === i), onclick: () => focusViolation(i, true) },
      el('span', { class: 'cl', text: '× ' + v.clause }), clip(fmtDetail(v.detail), 140))))));
    if (tl.focusViol != null && vs[tl.focusViol]) parts.push(stmt(vs[tl.focusViol].clause, vs[tl.focusViol]));
  }
  const src = cur.verdictSource === 'build'
    ? [`Computed at build by checker.check on this file (commit `, el('a', { href: `${site.repo}/commit/${site.build.sha}` }, el('code', { text: site.build.short })), '). ']
    : cur.verdictSource === 'browser' ? [`Computed in your browser by the repository's checker (Pyodide) in ${cur.seconds.toFixed(2)} s. `] : [];
  const rerun = el('button', { type: 'button', class: 'act', onclick: rerunInBrowser }, cur.verdictSource === 'browser' ? '[ Run again ]' : '[ Re-run in your browser ]');
  parts.push(el('p', { class: 'verdict-src' }, ...src, rerun));
  if (cur.compare) parts.push(el('p', { class: cur.compare.same ? 'okbox' : 'errbox', text: cur.compare.text }));
  verdictEl.replaceChildren(...parts);
}

const clip = (t, n) => t.length > n ? t.slice(0, n) + '…' : t;

function stmt(clause, v, standalone = false) {
  const c = site.clauses[clause];
  if (!c) return el('p', { text: clause });
  const why = site.why[clause];
  return el('div', { class: 'stmt' },
    standalone ? el('p', {}, el('b', { text: `Clause ${clause}. ` }), why || '') : null,
    v ? el('p', { class: 'detail', title: v.detail, text: fmtDetail(v.detail) }) : null,
    v && v.record_ids.length && !standalone ? el('p', { class: 'cites' }, v.record_ids.length > 1 ? 'Cited records: ' : 'Cited record: ',
      ...v.record_ids.slice(0, 12).flatMap((id, k) => [k ? ' ' : '', el('button', { type: 'button', class: 'act', onclick: () => select(id, true, true) }, id)]),
      v.record_ids.length > 12 ? ` and ${v.record_ids.length - 12} more` : '') : null,
    el('pre', { text: c.text }),
    !standalone && why ? el('p', { class: 'dim', text: why }) : null,
    el('p', { class: 'verdict-src' }, 'Formal statement from ', el('a', { href: `${site.repo}/blob/${site.branch}/${c.module}` }, el('code', { text: c.module })), '.'));
}

async function rerunInBrowser() {
  if (!cur) return;
  const before = cur.verdictSource === 'build' ? cur.violations : null;
  verdictEl.prepend(el('p', { class: 'dim', 'data-pyline': '', text: 'Loading Python…' }));
  const off = onStatus(s => { const p = verdictEl.querySelector('[data-pyline]'); if (p) p.textContent = s.text; });
  try {
    const res = await runPy('check', { jsonl: cur.text, env: cur.envText });
    cur.violations = res.violations; cur.verdictSource = 'browser'; cur.seconds = res.seconds;
    if (before) {
      const same = canonical(before) === canonical(res.violations);
      cur.compare = { same, text: same ? `Same verdict as the build: ${res.violations.length} violation${res.violations.length === 1 ? '' : 's'}, identical clauses, record ids and details.` : 'The browser verdict differs from the build verdict. Both ran the same checker source; please report this.' };
    } else cur.compare = null;
    const keepSel = tl.selected;
    const model = buildModel(cur.records, cur.env, cur.violations);
    const [a, b] = [tl.v0, tl.v1];
    tl.model = model; tl.layout(); tl.v0 = a; tl.v1 = b; tl.selected = keepSel;
    tl.draw(); drawOver();
    renderVerdict();
    say(`Checker finished: ${res.violations.length} violations.`);
  } catch (e) {
    verdictEl.prepend(el('p', { class: 'errbox', text: e.message }));
  } finally {
    off();
    const p = verdictEl.querySelector('[data-pyline]'); if (p) p.remove();
  }
}

function focusViolation(i, zoom) {
  tl.focusViol = tl.focusViol === i && zoom ? null : i;
  if (tl.focusViol != null) {
    const v = cur.violations[i];
    if (zoom) { tl.revealMany(v.record_ids); sweepTo(v.record_ids); }
    if (v.record_ids[0]) select(v.record_ids[0], false, true);
    say(`Violation ${v.clause}: ${fmtDetail(v.detail)}`);
  }
  renderVerdict();
  tl.draw(); drawOver(); writeHashSoon();
}

// ---------------------------------------------------------------------------------------------------------
function select(id, reveal = true, keepViol = false) {
  tl.selected = id;
  const r = tl.model.byId.get(id);
  if (!r) return;
  if (reveal) tl.reveal(id);
  const hit = tl.model.itemOf.get(id);
  if (hit) { const i = tl.rows.findIndex(x => x.lane === hit.lane); if (i >= 0) laneIdx = i; }
  renderInspector(r);
  if (!keepViol) { /* keep the focused violation unless another one cites this record */ }
  tl.draw(); writeHashSoon();
  if (!tableEl.hidden) renderTable();
}

const FIELD_ORDER = ['id', 'src', 'rt', 'kind', 'op', 'status', 'machine', 'lineage', 'worker', 'boot', 'seq', 't_req', 't_ack', 't_send', 'state', 'step', 'fault', 'target', 'point'];

function renderInspector(r) {
  const m = tl.model;
  const rows = [];
  const keys = [...FIELD_ORDER.filter(k => k in r), ...Object.keys(r).filter(k => !FIELD_ORDER.includes(k) && !k.startsWith('_'))];
  for (const k of keys) {
    let v = r[k], title = null;
    // times: from the first record first (what the axis shows), the recorded value in the tooltip and the raw record
    if ((k === 'rt' || k === 't_req' || k === 't_ack' || k === 't_send' || k === 'host_rt') && typeof v === 'number') { title = `${k} = ${v.toFixed(6)}`; v = `${fmtT(v - m.t0)} from first`; }
    else if (typeof v === 'object' && v !== null) v = JSON.stringify(v).length > 160 ? JSON.stringify(v).slice(0, 160) + '…' : JSON.stringify(v);
    rows.push(el('dt', { text: k }), el('dd', { text: String(v), title }));
  }
  if (r.src === 'probe' && r.machine && m.machines.find(M => M.id === r.machine)) {
    const M = m.machines.find(M => M.id === r.machine);
    if (M.lineage && M.lineage !== r.lineage) rows.push(el('dt', { text: 'lineage (checker)' }), el('dd', { text: `${M.lineage}: rewritten from the driver's record by store.history.fix_lineage` }));
  }
  const cites = m.cited.get(r.id) || [];
  const link = new URL(location.href); link.hash = new URLSearchParams({ s: cur.meta.id || '', r: r.id }).toString();
  const copy = el('button', { type: 'button', class: 'act', onclick: async () => { try { await navigator.clipboard.writeText(link.href); copy.textContent = '[ Copied ]'; } catch (e) { copy.textContent = '[ Copy failed ]'; } setTimeout(() => copy.textContent = '[ Copy permalink ]', 1600); } }, '[ Copy permalink ]');
  inspEl.replaceChildren(
    el('div', { class: 'hd' }, el('span', { class: 'sw', style: `background:var(--s-${r.src})` }), el('b', { text: r.src }), el('code', { text: r.kind || r.op || r.fault || r.step || r.state || '' }),
      cites.length ? el('span', { class: 'chip chip-crit', text: `× cited by ${cites.map(i => m.violations[i].clause).join(', ')}` }) : null),
    el('dl', {}, ...rows),
    cites.length ? el('div', { class: 'cites' }, ...cites.map(i => el('button', { type: 'button', class: 'act', onclick: () => focusViolation(i, true) }, `[ Show ${m.violations[i].clause} ]`))) : null,
    el('div', { class: 'links' }, el('a', { href: link.href, class: 'act' }, '[ Permalink ]'), copy),
    el('details', {}, el('summary', { text: 'Raw record' }), el('pre', { text: JSON.stringify(Object.fromEntries(Object.entries(r).filter(([k]) => !k.startsWith('_'))), null, 1) })));
  say(`${r.src} ${r.kind || r.op || r.state || ''} ${r.id} at ${fmtT(r.rt - m.t0)}${cites.length ? ', cited by a violation' : ''}`);
}

// the overview's scan, once: it sweeps the window up to the first cited record and stops there
let sweepRaf = 0;
function sweepTo(ids) {
  cancelAnimationFrame(sweepRaf); tl.scan = null;
  const ts = ids.map(id => tl.model.itemOf.get(id)).filter(Boolean).map(h => h.it.t);
  if (!ts.length || reducedMotion()) return;
  const to = Math.min(...ts), begin = performance.now(), dur = 650;
  const step = (now) => {
    const p = Math.min(1, (now - begin) / dur), e = 1 - (1 - p) ** 3;
    tl.scan = tl.v0 + (to - tl.v0) * e; tl.draw();
    if (p < 1) sweepRaf = requestAnimationFrame(step); else setTimeout(() => { tl.scan = null; tl.draw(); }, 160);
  };
  sweepRaf = requestAnimationFrame(step);
}

function say(t) { announce.textContent = ''; setTimeout(() => announce.textContent = t, 30); }

// ---------------------------------------------------------------------------------------------------------
// pointer: drag pans, ctrl/cmd + wheel zooms, wheel scrolls lanes, pinch zooms
const pointers = new Map();
let drag = null, pinch = null, moved = false;
stage.addEventListener('pointerdown', (e) => {
  stage.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, { x: e.offsetX, y: e.offsetY });
  moved = false;
  if (pointers.size === 1) drag = { x: e.offsetX, y: e.offsetY, sy: tl.scrollY };
  else if (pointers.size === 2) { const [a, b] = [...pointers.values()]; pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), span: tl.v1 - tl.v0, v0: tl.v0, cx: (a.x + b.x) / 2 }; drag = null; }
});
stage.addEventListener('pointermove', (e) => {
  if (pointers.has(e.pointerId)) pointers.set(e.pointerId, { x: e.offsetX, y: e.offsetY });
  if (pinch && pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    const d = Math.hypot(a.x - b.x, a.y - b.y) || 1;
    const tc = pinch.v0 + (pinch.cx - tl.plotX) / tl.plotW * pinch.span;
    const ns = pinch.span * pinch.d / d;
    const f = (pinch.cx - tl.plotX) / tl.plotW;
    tl.setWindow(tc - f * ns, tc - f * ns + ns); moved = true; drawOver(); writeHashSoon();
    return;
  }
  if (drag) {
    const dx = e.offsetX - drag.x, dy = e.offsetY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) { moved = true; stage.classList.add('dragging'); }
    if (moved) { tl.pan(dx); drag.x = e.offsetX; tl.scrollY = drag.sy - dy; tl.clampScroll(); drawOver(); writeHashSoon(); hideTip(); }
    return;
  }
  const id = tl.hitTest(e.offsetX, e.offsetY);
  if (id !== tl.hover) { tl.hover = id; tl.request(); }
  if (id) showTip(id, e.offsetX, e.offsetY); else hideTip();
});
const end = (e) => {
  pointers.delete(e.pointerId);
  if (pointers.size < 2) pinch = null;
  if (drag && !moved && pointers.size === 0) { const id = tl.hitTest(e.offsetX, e.offsetY); if (id) select(id, false); }
  if (pointers.size === 0) drag = null;
  stage.classList.remove('dragging');
};
stage.addEventListener('pointerup', end);
stage.addEventListener('pointercancel', end);
stage.addEventListener('pointerleave', () => { tl.hover = null; tl.request(); hideTip(); });
stage.addEventListener('wheel', (e) => {
  e.preventDefault();
  if (e.ctrlKey || e.metaKey) tl.zoomAt(Math.exp(e.deltaY * 0.0025), e.offsetX);
  else if (Math.abs(e.deltaX) > Math.abs(e.deltaY) || e.shiftKey) tl.pan(-(e.shiftKey ? e.deltaY : e.deltaX));
  else tl.scrollBy(e.deltaY);
  drawOver(); writeHashSoon(); hideTip();
}, { passive: false });
stage.addEventListener('dblclick', (e) => { tl.zoomAt(0.5, e.offsetX); drawOver(); writeHashSoon(); });

function showTip(id, x, y) {
  const r = tl.model.byId.get(id);
  const lines = [`${r.src} · ${r.kind || r.op || r.state || r.fault || r.step || ''}`, `${r.id} · ${fmtT(r.rt - tl.model.t0)}`];
  if (r.machine) lines.push(`machine ${shortId(r.machine)}${r.worker ? ' · ' + r.worker : ''}`);
  if (r.src === 'driver') lines.push(`status ${r.status}${typeof r.t_ack === 'number' ? ` · ${((r.t_ack - r.t_req) * 1e3).toFixed(1)} ms` : ' · no ack'}`);
  const cites = tl.model.cited.get(id);
  if (cites) lines.push('× cited by ' + cites.map(i => tl.model.violations[i].clause).join(', '));
  tip.textContent = lines.join('\n');
  tip.hidden = false;
  const w = tip.offsetWidth, h = tip.offsetHeight;
  tip.style.left = Math.min(x + 14, stage.clientWidth - w - 8) + 'px';
  tip.style.top = (y + 16 + h > stage.clientHeight ? y - h - 10 : y + 16) + 'px';
}
function hideTip() { tip.hidden = true; }

// keyboard
stage.addEventListener('keydown', (e) => {
  if (!tl.model) return;
  const k = e.key;
  const rows = tl.rows;
  const laneOk = i => rows[i] && rows[i].lane.kind !== 'group';
  const selectedItem = () => tl.selected && tl.model.itemOf.get(tl.selected);
  if (k === '+' || k === '=') { tl.zoomAt(0.6); }
  else if (k === '-' || k === '_') { tl.zoomAt(1 / 0.6); }
  else if (k === '0') { tl.fit(); tl.request(); }
  else if (k === 'ArrowLeft' || k === 'ArrowRight') {
    if (!laneOk(laneIdx)) laneIdx = rows.findIndex((r, i) => laneOk(i));
    const its = tl.laneRecords(rows[laneIdx].lane);
    if (!its.length) return;
    const h = selectedItem();
    let i = h && h.lane === rows[laneIdx].lane ? its.indexOf(h.it) : (k === 'ArrowRight' ? -1 : its.length);
    i = Math.max(0, Math.min(its.length - 1, i + (k === 'ArrowRight' ? 1 : -1)));
    select(its[i].rec.id);
  } else if (k === 'ArrowUp' || k === 'ArrowDown') {
    let i = laneIdx;
    do { i += k === 'ArrowDown' ? 1 : -1; } while (i >= 0 && i < rows.length && !laneOk(i));
    if (!laneOk(i)) return;
    laneIdx = i;
    const its = tl.laneRecords(rows[i].lane);
    const h = selectedItem();
    const t = h ? h.it.t : (tl.v0 + tl.v1) / 2;
    let best = its[0];
    for (const it of its) if (Math.abs(it.t - t) < Math.abs(best.t - t)) best = it;
    if (best) select(best.rec.id);
  } else if (k === 'Home' || k === 'End') {
    const its = laneOk(laneIdx) ? tl.laneRecords(rows[laneIdx].lane) : [];
    if (its.length) select(its[k === 'Home' ? 0 : its.length - 1].rec.id);
  } else if (k === 'Escape') { tl.selected = null; tl.focusViol = null; renderVerdict(); tl.draw(); }
  else return;
  e.preventDefault(); drawOver(); writeHashSoon();
});

$('[data-zoom="in"]').addEventListener('click', () => { tl.zoomAt(0.6); drawOver(); writeHashSoon(); });
$('[data-zoom="out"]').addEventListener('click', () => { tl.zoomAt(1 / 0.6); drawOver(); writeHashSoon(); });
$('[data-zoom="fit"]').addEventListener('click', () => { tl.fit(); tl.request(); drawOver(); writeHashSoon(); });

// search
searchEl.addEventListener('input', () => {
  const q = searchEl.value.trim().toLowerCase();
  if (!q || !tl.model) { tl.match = null; tl.draw(); return; }
  const set = new Set();
  for (const r of tl.model.recs) {
    if ([r.id, r.machine, r.op, r.kind, r.state, r.fault, r.worker, r.lineage, r.point, r.src_id].some(v => v != null && String(v).toLowerCase().includes(q))) set.add(r.id);
  }
  tl.match = set; tl.draw();
  say(`${set.size} records match.`);
});
searchEl.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && tl.match && tl.match.size) { const first = [...tl.match][0]; select(first); stage.focus(); }
});

// ---------------------------------------------------------------------------------------------------------
// overview strip: record density, cited records, current window; drag to choose a window
const octx = over.getContext('2d', { willReadFrequently: true });  // CPU canvas, as in timeline.js
function drawOver() {
  if (!tl.model) return;
  const r = over.getBoundingClientRect(), dpr = Math.min(devicePixelRatio || 1, 2);
  over.width = Math.round(r.width * dpr); over.height = Math.round(r.height * dpr);
  const W = r.width, H = r.height, c = tl.c, m = tl.model;
  octx.setTransform(dpr, 0, 0, dpr, 0, 0);
  octx.fillStyle = c.panel; octx.fillRect(0, 0, W, H);
  const x0 = tl.plotX, w = W - x0 - 10;
  const span = m.t1 - m.t0 || 1;
  const bins = new Float32Array(Math.max(1, Math.floor(w / 2)));
  for (const rec of m.recs) { const i = Math.min(bins.length - 1, Math.floor((rec.rt - m.t0) / span * bins.length)); bins[i]++; }
  const max = Math.max(1, ...bins);
  octx.fillStyle = c.ink3;
  for (let i = 0; i < bins.length; i++) if (bins[i]) { const h = Math.max(1, Math.sqrt(bins[i] / max) * (H - 12)); octx.fillRect(x0 + i * 2, H - 4 - h, 1.5, h); }
  octx.fillStyle = c.crit;
  for (const [id] of m.cited) { const rec = m.byId.get(id); if (rec) { const x = x0 + (rec.rt - m.t0) / span * w; octx.fillRect(x - 1, 2, 2, H - 4); } }
  const a = x0 + (tl.v0 - m.t0) / span * w, b = x0 + (tl.v1 - m.t0) / span * w;
  octx.fillStyle = c.accent; octx.globalAlpha = .12; octx.fillRect(a, 0, Math.max(2, b - a), H); octx.globalAlpha = 1;
  octx.strokeStyle = c.accent; octx.strokeRect(a + .5, .5, Math.max(2, b - a) - 1, H - 1);
  octx.font = `500 10px ${c.mono}`; octx.fillStyle = c.ink2; octx.textBaseline = 'middle';
  octx.fillText('whole trial', 8, H / 2);
}
let brush = null;
const overT = (x) => { const m = tl.model, w = over.clientWidth - tl.plotX - 10; return m.t0 + (x - tl.plotX) / w * (m.t1 - m.t0); };
over.parentElement.addEventListener('pointerdown', (e) => { over.parentElement.setPointerCapture(e.pointerId); brush = { x: e.offsetX }; });
over.parentElement.addEventListener('pointermove', (e) => {
  if (!brush) return;
  const a = overT(Math.min(brush.x, e.offsetX)), b = overT(Math.max(brush.x, e.offsetX));
  if (Math.abs(e.offsetX - brush.x) > 3) { tl.setWindow(a, b); drawOver(); }
});
over.parentElement.addEventListener('pointerup', (e) => {
  if (brush && Math.abs(e.offsetX - brush.x) <= 3) { const t = overT(e.offsetX), s = tl.v1 - tl.v0; tl.setWindow(t - s / 2, t + s / 2); drawOver(); }
  brush = null; writeHashSoon();
});

// ---------------------------------------------------------------------------------------------------------
// table view: every visible record, virtualised
const ROW_H = 27;
tableBtn.addEventListener('click', () => {
  const on = tableEl.hidden;
  tableEl.hidden = !on; tableBtn.setAttribute('aria-pressed', String(on));
  tableBtn.textContent = on ? '[ Timeline view ]' : '[ Table view ]';
  stage.hidden = on; over.parentElement.hidden = on; $('.vw-help').hidden = on;
  if (on) renderTable(true); else { tl.resize(); drawOver(); }
});
let tableRows = [];
function renderTable(rebuild = true) {
  const m = tl.model; if (!m) return;
  if (rebuild) tableRows = m.recs.filter(r => !tl.hidden.has(r.src) && !(r.src === 'probe' && tl.hidden.has('k:' + r.kind)) && (!tl.match || tl.match.has(r.id)));
  if (!tableEl.firstChild) {
    tableEl.innerHTML = '<table><caption class="sr-only">Records in receive order</caption><thead><tr><th scope="col">t</th><th scope="col">src</th><th scope="col">kind / op</th><th scope="col">machine</th><th scope="col">lineage</th><th scope="col">id</th><th scope="col">violation</th></tr></thead><tbody></tbody></table>';
    tableEl.addEventListener('scroll', () => renderTable(false));
  }
  const tb = tableEl.querySelector('tbody');
  const top = tableEl.scrollTop, vh = tableEl.clientHeight || 600;
  const a = Math.max(0, Math.floor(top / ROW_H) - 10), b = Math.min(tableRows.length, Math.ceil((top + vh) / ROW_H) + 10);
  const frag = document.createDocumentFragment();
  frag.append(el('tr', { 'aria-hidden': 'true', style: `height:${a * ROW_H}px` }));
  for (let i = a; i < b; i++) {
    const r = tableRows[i];
    const cites = m.cited.get(r.id);
    frag.append(el('tr', { class: cites ? 'cited' : '', 'aria-selected': String(tl.selected === r.id), style: `height:${ROW_H}px` },
      el('td', { text: fmtT(r.rt - m.t0) }), el('td', { text: r.src }), el('td', { text: r.kind || r.op || r.state || r.fault || r.step || '' }),
      el('td', { text: shortId(r.machine), title: r.machine || '' }), el('td', { text: (m.machines.find(M => M.id === r.machine) || {}).lineage || r.lineage || '' }),
      el('td', {}, el('button', { type: 'button', onclick: () => select(r.id, true) }, r.id)),
      el('td', { text: cites ? '× ' + cites.map(j => m.violations[j].clause).join(', ') : '' })));
  }
  frag.append(el('tr', { 'aria-hidden': 'true', style: `height:${(tableRows.length - b) * ROW_H}px` }));
  tb.replaceChildren(frag);
}

// ---------------------------------------------------------------------------------------------------------
// opening your own files
async function openFiles(files) {
  const list = [...files];
  const hist = list.find(f => /\.jsonl(\.gz)?$/.test(f.name)) || list.find(f => !f.name.endsWith('.env.json'));
  const envF = list.find(f => f.name.endsWith('.env.json'));
  if (!hist) { verdictEl.replaceChildren(el('p', { class: 'errbox', text: 'Choose a history .jsonl file (and, if you have it, its .env.json).' })); return; }
  try {
    const text = await blobText(hist);
    const records = parseJSONL(text);
    const bad = records.findIndex(r => typeof r !== 'object' || r === null || !('src' in r) || typeof r.rt !== 'number' || !('id' in r));
    if (bad >= 0) throw new Error(`record ${bad + 1} lacks src, rt or id (docs/history-schema.md)`);
    const envText = envF ? await envF.text() : null;
    const env = envText ? JSON.parse(envText) : {};
    const meta = { id: '', title: hist.name, kind: 'file', description: `Your file ${hist.name}${envF ? ` with ${envF.name}` : ', no env.json (lineage_parent is taken as empty)'}. It stays in this browser tab; nothing is uploaded.` };
    const opt = el('option', { value: '', text: hist.name });
    sel.prepend(opt); sel.value = '';
    show({ meta, records, env, violations: null, verdictSource: null, text, envText });
    rerunInBrowser();
  } catch (e) {
    verdictEl.replaceChildren(el('p', { class: 'errbox', text: `Could not read ${hist.name}: ${e.message}` }));
  }
}
fileIn.addEventListener('change', () => { if (fileIn.files.length) openFiles(fileIn.files); fileIn.value = ''; });
let dragDepth = 0;
root.addEventListener('dragenter', (e) => { if ([...e.dataTransfer.types].includes('Files')) { dragDepth++; drop.hidden = false; e.preventDefault(); } });
root.addEventListener('dragover', (e) => { if ([...e.dataTransfer.types].includes('Files')) e.preventDefault(); });
root.addEventListener('dragleave', () => { if (--dragDepth <= 0) { dragDepth = 0; drop.hidden = true; } });
root.addEventListener('drop', (e) => { e.preventDefault(); dragDepth = 0; drop.hidden = true; if (e.dataTransfer.files.length) openFiles(e.dataTransfer.files); });

sel.addEventListener('change', () => { if (sel.value) { tl.focusViol = null; loadSample(sel.value); } });
window.addEventListener('hashchange', () => {
  const hp = hashParams();
  if (hp.get('s') && cur && hp.get('s') !== cur.meta.id) { sel.value = hp.get('s'); loadSample(hp.get('s'), hp); }
  else if (hp.get('r') && tl.model && tl.model.byId.has(hp.get('r')) && hp.get('r') !== tl.selected) select(hp.get('r'));
});
new ResizeObserver(() => { tl.resize(); drawOver(); }).observe(stage);
window.addEventListener('bs-theme', () => { tl.readColors(); tl.draw(); drawOver(); });

init();
