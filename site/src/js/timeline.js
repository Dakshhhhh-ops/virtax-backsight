// Swimlane timeline of one Backsight history (docs/history-schema.md), drawn on a canvas.
// The model groups records for display only; every verdict comes from the Python checker.

const PROBE_LANES = [
  ['heartbeat', ['heartbeat']],
  ['clock', ['clock', 'timer']],
  ['canary', ['canary_g', 'canary_g_span', 'canary_read']],
  ['disk', ['disk_flushed', 'disk_read', 'disk_format']],
];
const PROBE_LANE_OF = Object.fromEntries(PROBE_LANES.flatMap(([l, ks]) => ks.map(k => [k, l])));
const DIAMOND = new Set(['canary_read', 'disk_read', 'disk_format', 'entropy', 'size', 'echo', 'echo_req']);
export const SOURCES = ['driver', 'event', 'moving', 'probe', 'nemesis', 'harness'];

const num = v => typeof v === 'number' && isFinite(v);

export function parseJSONL(text) {
  // same rule as store/history.py:read_history: a torn last line is dropped, any other bad line is an error
  const lines = text.split('\n');
  const out = [];
  for (let i = 0; i < lines.length; i++) {
    const s = lines[i].trim();
    if (!s) continue;
    try { out.push(JSON.parse(s)); } catch (e) {
      if (i === lines.length - 1) break;
      throw new Error(`line ${i + 1} is not JSON: ${e.message}`);
    }
  }
  return out;
}

export function shortId(m) {
  if (!m) return '';
  const s = String(m);
  return s.length > 14 ? s.slice(0, 4) + '…' + s.slice(-6) : s;
}

function bisect(items, t) {
  let lo = 0, hi = items.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (items[mid].t < t) lo = mid + 1; else hi = mid; }
  return lo;
}

export function buildModel(records, env = {}, violations = []) {
  const recs = records.map((r, i) => ({ ...r, _i: i })).filter(r => num(r.rt));
  recs.sort((a, b) => a.rt - b.rt || a._i - b._i);
  const byId = new Map(recs.map(r => [r.id, r]));
  let t0 = Infinity, t1 = -Infinity;
  for (const r of recs) {
    for (const k of ['rt', 't_req', 't_ack', 't_send']) if (num(r[k])) { t0 = Math.min(t0, r[k]); t1 = Math.max(t1, r[k]); }
  }
  if (!isFinite(t0)) { t0 = 0; t1 = 1; }
  if (t1 - t0 < 1e-6) t1 = t0 + 1e-3;

  // display lineage: the driver's args.lineage for a machine wins, as store.history.fix_lineage does for the checker
  const owner = new Map();
  for (const r of recs) if (r.src === 'driver' && r.machine && r.args && r.args.lineage) owner.set(r.machine, r.args.lineage);

  const machines = new Map();
  const mach = m => {
    if (!machines.has(m)) machines.set(m, { id: m, lineage: owner.get(m) || null, workers: new Set(), boots: [], first: Infinity, recs: 0 });
    return machines.get(m);
  };
  for (const r of recs) {
    if (r.machine == null) continue;
    const M = mach(r.machine);
    M.first = Math.min(M.first, r.rt); M.recs++;
    if (r.src === 'probe') {
      if (r.worker) M.workers.add(r.worker);
      if (!M.lineage && r.lineage) M.lineage = r.lineage;
      if (r.boot && !M.boots.includes(r.boot)) M.boots.push(r.boot);
    }
  }

  // lineage tree: env.lineage_parent plus the driver ops that made each lineage
  const parent = { ...(env.lineage_parent || {}) };
  const via = {};
  for (const r of recs) {
    if (r.src !== 'driver' || !r.args || !r.args.lineage) continue;
    const L = r.args.lineage;
    if (!via[L]) via[L] = { op: r.op, point: r.point || null, parentMachine: r.args.parent || null, rec: r.id };
  }
  const lineages = new Set([...Object.keys(parent), ...Object.values(parent)]);
  for (const M of machines.values()) if (M.lineage) lineages.add(M.lineage);

  // lanes
  const lanes = [];
  const itemOf = new Map();
  const addItem = (lane, it) => { lane.items.push(it); itemOf.set(it.rec.id, { lane, it }); };
  const lane = (o) => { const l = { items: [], maxDur: 0, h: 18, ...o }; lanes.push(l); return l; };

  const harness = lane({ id: 'harness', label: 'harness', src: 'harness' });
  const nemesis = lane({ id: 'nemesis', label: 'nemesis', src: 'nemesis' });
  const cluster = lane({ id: 'cluster', label: 'cluster ops', src: 'driver', sub: 'machine: none' });
  for (const r of recs) {
    if (r.src === 'harness') addItem(harness, { t: r.rt, rec: r, shape: 'marker', label: r.kind });
    else if (r.src === 'nemesis') addItem(nemesis, { t: num(r.t_send) ? r.t_send : r.rt, rec: r, shape: 'diamond', label: `${r.fault || ''} ${r.target || ''}`.trim() });
    else if (r.src === 'driver' && r.machine == null) addItem(cluster, spanItem(r));
  }

  const order = [...machines.values()].sort((a, b) => a.first - b.first);
  const perMachine = new Map();
  for (const M of order) {
    const g = lane({ id: 'g:' + M.id, kind: 'group', machine: M.id, h: 22, label: shortId(M.id), sub: [M.lineage, [...M.workers].join(' ')].filter(Boolean).join(' · ') });
    const sub = {
      ops: lane({ id: M.id + ':ops', label: 'ops', src: 'driver', machine: M.id }),
      state: lane({ id: M.id + ':state', label: 'state', src: 'event', machine: M.id }),
    };
    for (const [l] of PROBE_LANES) sub[l] = lane({ id: M.id + ':' + l, label: l, src: 'probe', machine: M.id });
    sub.other = lane({ id: M.id + ':other', label: 'other', src: 'probe', machine: M.id });
    perMachine.set(M.id, { group: g, sub });
  }
  const events = new Map();
  for (const r of recs) {
    if (r.machine == null) continue;
    const P = perMachine.get(r.machine);
    if (!P) continue;
    if (r.src === 'driver') addItem(P.sub.ops, spanItem(r));
    else if (r.src === 'event') { if (!events.has(r.machine)) events.set(r.machine, []); events.get(r.machine).push(r); }
    else if (r.src === 'moving') addItem(P.sub.state, { t: r.rt, rec: r, shape: 'diamond', src: 'moving', label: r.step });
    else if (r.src === 'probe') {
      const l = PROBE_LANE_OF[r.kind] || 'other';
      // finalize folds canary_g reports no clause reads into one span record (store/history.py:compact)
      if (r.kind === 'canary_g_span' && num(r.rt_from)) addItem(P.sub[l], { t: r.rt_from, t2: Math.max(r.rt_from, r.rt), rec: r, shape: 'seg', label: `${r.n} canary_g folded` });
      else addItem(P.sub[l], { t: r.rt, rec: r, shape: DIAMOND.has(r.kind) ? 'diamond' : 'tick', label: r.kind });
    }
  }
  for (const [m, evs] of events) {
    const P = perMachine.get(m);
    for (let i = 0; i < evs.length; i++) {
      const e = evs[i];
      if (e.state == null) { addItem(P.sub.state, { t: e.rt, rec: e, shape: 'tick', label: e.kind }); continue; }
      let j = i + 1;
      while (j < evs.length && evs[j].state == null) j++;
      const end = j < evs.length ? evs[j].rt : t1;
      addItem(P.sub.state, { t: e.rt, t2: e.state === 'removed' ? e.rt : end, rec: e, shape: 'seg', label: e.state });
    }
  }
  // worker changes and boots on the heartbeat lane (display markers, not verdicts)
  const marks = [];
  for (const [m, P] of perMachine) {
    let w = null, b = null;
    const probe = lanes.filter(l => l.machine === m && l.src === 'probe').flatMap(l => l.items).sort((x, y) => x.t - y.t);
    for (const it of probe) {
      const r = it.rec;
      if (r.boot && b !== null && r.boot !== b) marks.push({ machine: m, t: it.t, label: 'boot ' + String(r.boot).slice(0, 6), kind: 'boot' });
      if (r.kind === 'heartbeat' && r.worker && w !== null && r.worker !== w) marks.push({ machine: m, t: it.t, label: '→ ' + r.worker, kind: 'worker' });
      if (r.boot) b = r.boot;
      if (r.kind === 'heartbeat' && r.worker) w = r.worker;
    }
  }

  const kept = lanes.filter(l => l.kind === 'group' || l.items.length);
  for (const l of kept) {
    l.items.sort((a, b) => a.t - b.t);
    for (const it of l.items) if (num(it.t2)) l.maxDur = Math.max(l.maxDur, it.t2 - it.t);
  }
  // a group with no lanes left is dropped
  const final = kept.filter((l, i) => l.kind !== 'group' || (kept[i + 1] && kept[i + 1].machine === l.machine && kept[i + 1].kind !== 'group'));

  const cited = new Map();
  violations.forEach((v, vi) => (v.record_ids || []).forEach(id => {
    if (!cited.has(id)) cited.set(id, []);
    cited.get(id).push(vi);
  }));
  const counts = {};
  const kinds = {};
  for (const r of recs) {
    counts[r.src] = (counts[r.src] || 0) + 1;
    if (r.src === 'probe') kinds[r.kind] = (kinds[r.kind] || 0) + 1;
  }
  return { recs, byId, t0, t1, lanes: final, itemOf, machines: order, parent, via, lineages: [...lineages], marks, violations, cited, counts, kinds };
}

function spanItem(r) {
  const a = num(r.t_req) ? r.t_req : r.rt;
  const b = num(r.t_ack) ? r.t_ack : null;
  return { t: a, t2: b == null ? a : Math.max(a, b), open: b == null, rec: r, shape: 'span', label: r.op, err: r.status && r.status !== 'ok' };
}

// ------------------------------------------------------------------------------------------------------------
export class Timeline {
  constructor(canvas, opts = {}) {
    this.cv = canvas;
    // a CPU-backed canvas: thousands of 1 px marks raster fast on the CPU, and a GPU canvas costs a slow first frame
    // wherever the GPU is software (1.6 s in headless Chrome, where Lighthouse runs)
    this.ctx = canvas.getContext('2d', { willReadFrequently: true });
    this.opts = { labelW: 150, axisH: 26, compact: false, ...opts };
    this.model = null;
    this.v0 = 0; this.v1 = 1;
    this.scrollY = 0;
    this.hidden = new Set();      // sources / probe kinds filtered out
    this.selected = null;         // record id
    this.focusViol = null;        // violation index
    this.hover = null;
    this.scan = null;             // hero scan line time
    this.match = null;            // search match set
    this.dpr = 1;
    this.readColors();
    this._raf = 0;
  }

  readColors() {
    const cs = getComputedStyle(this.cv);
    const v = n => cs.getPropertyValue(n).trim();
    this.c = {
      panel: v('--panel'), ink: v('--ink'), ink2: v('--ink-2'), ink3: v('--ink-3'), rule: v('--rule'), rule2: v('--rule-2'),
      accent: v('--accent'), crit: v('--crit'), sunk: v('--sunk'),
      driver: v('--s-driver'), event: v('--s-event'), probe: v('--s-probe'), nemesis: v('--s-nemesis'), moving: v('--s-moving'), harness: v('--s-harness'),
      mono: v('--mono') || 'monospace',
    };
  }

  setModel(m) {
    this.model = m; this.scrollY = 0; this.selected = null; this.focusViol = null; this.hover = null; this.match = null;
    this.fit(); this.layout();
  }

  visibleLanes() {
    if (!this.model) return [];
    const out = [];
    const lanes = this.model.lanes;
    for (let i = 0; i < lanes.length; i++) {
      const l = lanes[i];
      if (l.kind === 'group') {
        const rest = [];
        for (let j = i + 1; j < lanes.length && lanes[j].machine === l.machine && lanes[j].kind !== 'group'; j++) if (this.laneOn(lanes[j])) rest.push(lanes[j]);
        if (rest.length) out.push(l);
        continue;
      }
      if (this.laneOn(l)) out.push(l);
    }
    return out;
  }

  laneOn(l) {
    if (this.hidden.has(l.src)) return false;
    if (l.src === 'probe') return l.items.some(it => !this.hidden.has('k:' + it.rec.kind));
    return true;
  }

  itemOn(it) {
    const r = it.rec;
    if (this.hidden.has(it.src || r.src)) return false;
    if (r.src === 'probe' && this.hidden.has('k:' + r.kind)) return false;
    return true;
  }

  layout() {
    const lanes = this.visibleLanes();
    let y = 0;
    this.rows = lanes.map(l => { const r = { lane: l, y, h: this.opts.compact ? Math.max(14, l.h - 4) : l.h }; y += r.h; return r; });
    this.contentH = y;
    this.clampScroll();
  }

  resize() {
    const r = this.cv.getBoundingClientRect();
    this.dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.W = Math.max(1, r.width); this.H = Math.max(1, r.height);
    this.cv.width = Math.round(this.W * this.dpr); this.cv.height = Math.round(this.H * this.dpr);
    if (this.W < 520 && !this.opts.compact) this.opts.labelW = 104;
    else if (!this.opts.compact) this.opts.labelW = 150;
    this.clampScroll();
    this.draw();
  }

  get plotX() { return this.opts.labelW; }
  get plotW() { return Math.max(10, this.W - this.opts.labelW - 10); }
  x(t) { return this.plotX + (t - this.v0) / (this.v1 - this.v0) * this.plotW; }
  t(x) { return this.v0 + (x - this.plotX) / this.plotW * (this.v1 - this.v0); }

  fit() {
    if (!this.model) return;
    const { t0, t1 } = this.model;
    const pad = (t1 - t0) * 0.03;
    this.v0 = t0 - pad; this.v1 = t1 + pad * 2;
  }

  zoomAt(factor, x) {
    if (!this.model) return;
    const tc = this.t(x == null ? this.plotX + this.plotW / 2 : x);
    const span = this.v1 - this.v0;
    const full = (this.model.t1 - this.model.t0) * 1.2 || 1;
    let ns = Math.min(full * 1.5, Math.max(1e-6, span * factor));
    const f = (tc - this.v0) / span;
    this.v0 = tc - f * ns; this.v1 = this.v0 + ns;
    this.request();
  }

  pan(dx) { const dt = dx / this.plotW * (this.v1 - this.v0); this.v0 -= dt; this.v1 -= dt; this.request(); }
  setWindow(a, b) { if (b - a > 1e-7) { this.v0 = a; this.v1 = b; this.request(); } }
  clampScroll() { const max = Math.max(0, (this.contentH || 0) - ((this.H || 0) - this.opts.axisH)); this.scrollY = Math.min(max, Math.max(0, this.scrollY || 0)); }
  scrollBy(dy) { this.scrollY += dy; this.clampScroll(); this.request(); }

  reveal(id, zoom = false) {
    const hit = this.model && this.model.itemOf.get(id);
    if (!hit) return;
    const { it, lane } = hit;
    const span = this.v1 - this.v0;
    if (zoom) {
      const w = Math.max((it.t2 || it.t) - it.t, (this.model.t1 - this.model.t0) / 60);
      this.v0 = it.t - w * 2; this.v1 = (it.t2 || it.t) + w * 2;
    } else if (it.t < this.v0 || it.t > this.v1) { this.v0 = it.t - span / 2; this.v1 = it.t + span / 2; }
    const row = this.rows.find(r => r.lane === lane);
    if (row) {
      const vh = this.H - this.opts.axisH;
      if (row.y < this.scrollY || row.y + row.h > this.scrollY + vh) { this.scrollY = row.y - vh / 3; this.clampScroll(); }
    }
    this.request();
  }

  revealMany(ids) {
    const its = ids.map(id => this.model.itemOf.get(id)).filter(Boolean);
    if (!its.length) return;
    let a = Math.min(...its.map(h => h.it.t)), b = Math.max(...its.map(h => h.it.t2 || h.it.t));
    const w = Math.max(b - a, (this.model.t1 - this.model.t0) / 40);
    this.v0 = a - w * 0.6; this.v1 = b + w * 0.6;
    const row = this.rows.find(r => r.lane === its[0].lane);
    if (row) { this.scrollY = row.y - 40; this.clampScroll(); }
    this.request();
  }

  request() { if (!this._raf) this._raf = requestAnimationFrame(() => { this._raf = 0; this.draw(); }); }

  // --------------------------------------------------------------------------------------------------------
  draw() {
    const { ctx, c } = this;
    if (!this.W || this.paused) return;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.fillStyle = c.panel; ctx.fillRect(0, 0, this.W, this.H);
    if (!this.model) return;
    const top = this.opts.axisH;
    const ticks = this.ticks();

    // grid
    ctx.strokeStyle = c.rule; ctx.lineWidth = 1;
    ctx.beginPath();
    for (const t of ticks) { const x = Math.round(this.x(t)) + .5; ctx.moveTo(x, top); ctx.lineTo(x, this.H); }
    ctx.stroke();

    ctx.save();
    ctx.beginPath(); ctx.rect(0, top, this.W, this.H - top); ctx.clip();
    const y0 = top - this.scrollY;
    // settled markers run the full height: clauses I1b and I6b judge only after one
    const settled = this.model.lanes.find(l => l.id === 'harness');
    if (settled && !this.hidden.has('harness')) {
      ctx.strokeStyle = c.rule2; ctx.setLineDash([2, 3]); ctx.beginPath();
      for (const it of settled.items) if (it.rec.kind === 'settled') { const x = Math.round(this.x(it.t)) + .5; ctx.moveTo(x, top); ctx.lineTo(x, this.H); }
      ctx.stroke(); ctx.setLineDash([]);
    }
    for (const row of this.rows) {
      const yy = y0 + row.y;
      if (yy + row.h < top || yy > this.H) continue;
      this.drawLane(row, yy);
    }
    this.drawMarks(y0);
    this.drawFocus(y0, top);
    ctx.restore();

    // label gutter (over the plot, so long spans never run under it)
    ctx.save();
    ctx.beginPath(); ctx.rect(0, top, this.plotX, this.H - top); ctx.clip();
    ctx.fillStyle = c.panel; ctx.fillRect(0, top, this.plotX - 4, this.H - top);
    for (const row of this.rows) {
      const yy = y0 + row.y;
      if (yy + row.h < top || yy > this.H) continue;
      this.drawLabel(row, yy);
    }
    ctx.restore();
    ctx.strokeStyle = c.rule2; ctx.beginPath(); ctx.moveTo(this.plotX - 4.5, top); ctx.lineTo(this.plotX - 4.5, this.H); ctx.stroke();

    // room left under the last lane: say where the lanes end, so blank paper never looks like missing data
    const end = y0 + this.contentH;
    if (!this.opts.compact && end < this.H - 28) {
      ctx.fillStyle = c.sunk; ctx.fillRect(0, end, this.W, this.H - end);
      ctx.font = `400 10.5px ${c.mono}`; ctx.textBaseline = 'middle'; ctx.fillStyle = c.ink3;
      ctx.fillText(`end of lanes · ${this.rows.filter(r => r.lane.kind !== 'group').length} lanes · the Show filters hide sources and kinds`, 8, end + 16);
    }
    this.drawAxis(ticks);
    if (this.scan != null) this.drawScan();
  }

  drawLabel(row, y) {
    const { ctx, c } = this; const l = row.lane;
    ctx.font = `${l.kind === 'group' ? 600 : 400} ${this.opts.compact ? 10 : 11}px ${c.mono}`;
    ctx.textBaseline = 'middle';
    if (l.kind === 'group') {
      ctx.fillStyle = c.ink; ctx.fillText(l.label, 8, y + row.h / 2 - (l.sub && !this.opts.compact ? 4 : 0));
      if (l.sub && !this.opts.compact) { ctx.font = `400 9.5px ${c.mono}`; ctx.fillStyle = c.ink3; ctx.fillText(l.sub.slice(0, 22), 8, y + row.h / 2 + 6); }
      return;
    }
    const indent = l.machine ? 18 : 8;
    ctx.fillStyle = c[l.src] || c.ink3; ctx.fillRect(indent - 10, y + row.h / 2 - 3, 6, 6);
    ctx.fillStyle = c.ink2; ctx.fillText(l.label, indent, y + row.h / 2 + .5);
  }

  drawLane(row, y) {
    const { ctx, c } = this; const l = row.lane;
    if (l.kind === 'group') {
      ctx.fillStyle = c.sunk; ctx.fillRect(this.plotX - 4, y, this.W, row.h);
      ctx.strokeStyle = c.rule2; ctx.beginPath(); ctx.moveTo(0, y + .5); ctx.lineTo(this.W, y + .5); ctx.stroke();
      return;
    }
    ctx.strokeStyle = c.rule; ctx.beginPath(); ctx.moveTo(this.plotX - 4, y + row.h - .5); ctx.lineTo(this.W, y + row.h - .5); ctx.stroke();
    const items = l.items;
    let i = Math.max(0, bisect(items, this.v0 - l.maxDur) - 1);
    const mid = y + row.h / 2;
    let lastPx = -1, lastColor = '';
    const hh = row.h;
    // more than one record per 2 px: draw thin translucent ticks so a dense point lane cannot read as a span
    const dense = (bisect(items, this.v1) - i) > this.plotW / 2;
    const bins = new Map(); let binCol = null;
    const pts = [], boxes = [], cands = [];  // mark extents in x order, then labels placed after every mark is drawn
    this._lane = { pts, boxes, cands };
    for (; i < items.length; i++) {
      const it = items[i];
      if (it.t > this.v1) break;
      if (!this.itemOn(it)) continue;
      const x = this.x(it.t);
      const col = c[it.src || it.rec.src] || c.ink;
      const dim = this.match && !this.match.has(it.rec.id);
      ctx.globalAlpha = dim ? .18 : 1;
      if (it.shape === 'span') {
        const x2 = Math.max(x + 2, this.x(it.t2));
        ctx.fillStyle = col;
        if (it.err) { ctx.strokeStyle = col; ctx.lineWidth = 1.5; ctx.strokeRect(x + .75, mid - 4.25, x2 - x - 1.5, 8.5); ctx.lineWidth = 1; }
        else roundRect(ctx, x, mid - 4, x2 - x, 8, 2);
        boxes.push([x, x2]);
        if (it.open) { ctx.setLineDash([3, 2]); ctx.strokeStyle = col; ctx.beginPath(); ctx.moveTo(x2, mid); ctx.lineTo(this.x(this.model.t1), mid); ctx.stroke(); ctx.setLineDash([]); }
        if (x2 - x > 34) this.lab(it.label, Math.max(x, this.plotX) + 4, mid, it.err ? col : '#fff', x2 - Math.max(x, this.plotX) - 8, boxes.length - 1);
        else this.lab(it.label, x2 + 3, mid, c.ink2, 80, null, boxes[boxes.length - 1]);
      } else if (it.shape === 'seg') {
        const x2 = Math.max(x + 1, this.x(it.t2));
        if (it.label === 'running') { ctx.globalAlpha = dim ? .1 : .28; ctx.fillStyle = col; ctx.fillRect(x, mid - 5, x2 - x, 10); ctx.globalAlpha = dim ? .18 : 1; }
        else if (it.label === 'removed' || it.label === 'failed') { ctx.strokeStyle = it.label === 'failed' ? c.ink : col; ctx.beginPath(); ctx.moveTo(x - 4, mid - 4); ctx.lineTo(x + 4, mid + 4); ctx.moveTo(x + 4, mid - 4); ctx.lineTo(x - 4, mid + 4); ctx.stroke(); }
        else { ctx.strokeStyle = col; ctx.setLineDash([3, 2]); ctx.strokeRect(x + .5, mid - 4.5, x2 - x - 1, 9); ctx.setLineDash([]); }
        ctx.fillStyle = col; ctx.fillRect(x, mid - 6, 1.5, 12);
        const cross = it.label === 'removed' || it.label === 'failed';
        if (cross) pts.push([x - 4, x + 4]); else boxes.push([x, x2, it.label === 'running']);  // running is a backdrop
        if (x2 - x > 50 && !this.opts.compact && !cross) this.lab(it.label, Math.max(x, this.plotX) + 5, mid, c.ink, x2 - Math.max(x, this.plotX) - 8, boxes.length - 1);
        else if (cross && !this.opts.compact) this.lab(it.label, x + 7, mid, c.ink2, 60, null, pts[pts.length - 1]);
      } else {
        const px = Math.round(x);
        if (dense && it.shape === 'tick') { const k = px >> 1; bins.set(k, (bins.get(k) || 0) + 1); binCol = col; continue; }  // counted, drawn below
        if (px === lastPx && col === lastColor && it.shape === 'tick' && !this.model.cited.has(it.rec.id)) continue;
        lastPx = px; lastColor = col;
        ctx.fillStyle = col;
        if (it.shape === 'diamond') {
          const s = this.opts.compact ? 3.5 : 4.5;
          pts.push([x - s, x + s]);
          ctx.beginPath(); ctx.moveTo(x, mid - s); ctx.lineTo(x + s, mid); ctx.lineTo(x, mid + s); ctx.lineTo(x - s, mid); ctx.closePath();
          ctx.fill(); ctx.strokeStyle = c.panel; ctx.lineWidth = 1; ctx.stroke();
        } else if (it.shape === 'marker') {
          ctx.fillRect(px, y + 3, 1, hh - 6);
          pts.push([px, px + 1]);
          if (!this.opts.compact) this.lab(it.label, px + 3, mid, c.ink3, 70, null, pts[pts.length - 1]);
        } else {
          ctx.fillRect(px - .5, mid - hh * .28, 1.5, hh * .56);
          pts.push([px - .5, px + 1]);
        }
      }
      ctx.globalAlpha = 1;
    }
    if (bins.size) this.drawDensity(bins, binCol, mid, hh);
    this.placeLabels(mid);
  }

  // A dense point lane as a comb: one 1 px tick per 2 px column, its height growing with the column's record count
  // (square root, so a lone record still shows), and the peak count per pixel at the lane's right end.
  drawDensity(bins, col, mid, hh) {
    const { ctx, c } = this;
    let max = 1; for (const n of bins.values()) max = Math.max(max, n);
    ctx.fillStyle = col;
    for (const [k, n] of bins) { const h = Math.max(2, hh * .56 * Math.sqrt(n / max)); ctx.fillRect(k * 2, mid - h / 2, 1, h); }
    ctx.font = `400 9.5px ${c.mono}`; ctx.textBaseline = 'middle'; ctx.textAlign = 'right';
    const s = `≤${Math.ceil(max / 2)}/px`, w = ctx.measureText(s).width + 6;
    ctx.fillStyle = c.panel; ctx.fillRect(this.W - w - 4, mid - 6, w + 4, 12);
    ctx.fillStyle = c.ink3; ctx.fillText(s, this.W - 5, mid + .5); ctx.textAlign = 'left';
  }

  // A label goes on only where its box (plus 3 px) clears every other label and every mark of the lane; a label
  // inside its own bar only has to clear the marks drawn over that bar. Labels outside a bar get a paper halo.
  placeLabels(mid) {
    const { ctx, c } = this; const { pts, boxes, cands } = this._lane;
    const placed = [];
    const hitPts = (a, b, skip) => {
      let lo = 0, hi = pts.length;  // pts are in x order: the first whose right edge reaches a
      while (lo < hi) { const m = (lo + hi) >> 1; if (pts[m][1] < a) lo = m + 1; else hi = m; }
      for (let k = lo; k < pts.length && pts[k][0] <= b; k++) if (pts[k] !== skip) return true;
      return false;
    };
    ctx.font = `400 10.5px ${c.mono}`; ctx.textBaseline = 'middle';
    for (const q of cands) {
      const maxW = Math.min(q.maxW, this.W - q.x - 4);
      if (q.x > this.W - 20 || maxW < 14) continue;
      const str = this.fitText(q.s, maxW); if (!str) continue;
      const w = ctx.measureText(str).width, a = q.x - 3, b = q.x + w + 3;
      if (placed.some(([p0, p1]) => a < p1 && b > p0)) continue;
      if (hitPts(a, b, q.owner)) continue;
      if (boxes.some((bx, k) => k !== q.own && bx !== q.owner && !bx[2] && a < bx[1] && b > bx[0])) continue;
      placed.push([a, b]);
      if (q.own == null) { ctx.lineWidth = 3; ctx.lineJoin = 'round'; ctx.strokeStyle = c.panel; ctx.strokeText(str, q.x, mid + .5); ctx.lineWidth = 1; }
      ctx.fillStyle = q.color; ctx.fillText(str, q.x, mid + .5);
    }
  }

  drawMarks(y0) {
    const { ctx, c } = this;
    for (const mk of this.model.marks) {
      if (mk.t < this.v0 || mk.t > this.v1 || this.hidden.has('probe')) continue;
      const rows = this.rows.filter(r => r.lane.machine === mk.machine && r.lane.src === 'probe');
      if (!rows.length) continue;
      const x = Math.round(this.x(mk.t)) + .5;
      const a = y0 + rows[0].y, b = y0 + rows[rows.length - 1].y + rows[rows.length - 1].h;
      ctx.strokeStyle = c.ink2; ctx.setLineDash(mk.kind === 'boot' ? [1, 2] : [4, 2]); ctx.beginPath(); ctx.moveTo(x, a); ctx.lineTo(x, b); ctx.stroke(); ctx.setLineDash([]);
      if (!this.opts.compact) this.text(mk.label, x + 3, a + 6, c.ink2, 90, 9.5);
    }
  }

  drawFocus(y0, top) {
    const { ctx, c, model } = this;
    const ring = (id, color, w) => {
      const hit = model.itemOf.get(id); if (!hit) return null;
      const row = this.rows.find(r => r.lane === hit.lane); if (!row) return null;
      const x = this.x(hit.it.t), y = y0 + row.y + row.h / 2;
      ctx.strokeStyle = color; ctx.lineWidth = w;
      if (hit.it.shape === 'span' || hit.it.shape === 'seg') {
        const x2 = Math.max(x + 4, this.x(hit.it.t2));
        ctx.strokeRect(x - 3, y - 7, x2 - x + 6, 14);
      } else { ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.stroke(); }
      ctx.lineWidth = 1;
      return { x, y };
    };
    // every cited record: red ring and a cross, so a violation never relies on colour alone
    const vis = this.focusViol == null ? null : new Set(model.violations[this.focusViol].record_ids);
    for (const [id] of model.cited) {
      const on = !vis || vis.has(id);
      ctx.globalAlpha = on ? 1 : .35;
      const p = ring(id, c.crit, on && vis ? 2 : 1.5);
      if (p) { ctx.strokeStyle = c.crit; ctx.beginPath(); ctx.moveTo(p.x + 6, p.y - 10); ctx.lineTo(p.x + 10, p.y - 6); ctx.moveTo(p.x + 10, p.y - 10); ctx.lineTo(p.x + 6, p.y - 6); ctx.stroke(); }
      ctx.globalAlpha = 1;
    }
    if (vis) {
      const ps = [...vis].map(id => model.itemOf.get(id)).filter(Boolean);
      ctx.strokeStyle = c.crit; ctx.setLineDash([2, 3]); ctx.beginPath();
      for (const h of ps) { const x = Math.round(this.x(h.it.t)) + .5; ctx.moveTo(x, top); ctx.lineTo(x, this.H); }
      ctx.stroke(); ctx.setLineDash([]);
    }
    if (this.hover && this.hover !== this.selected) ring(this.hover, c.ink3, 1);
    if (this.selected) {
      const p = ring(this.selected, c.accent, 2);
      if (p) { ctx.strokeStyle = c.accent; ctx.globalAlpha = .5; ctx.beginPath(); ctx.moveTo(Math.round(p.x) + .5, top); ctx.lineTo(Math.round(p.x) + .5, this.H); ctx.stroke(); ctx.globalAlpha = 1; }
    }
  }

  drawAxis(ticks) {
    const { ctx, c } = this; const h = this.opts.axisH;
    ctx.fillStyle = c.panel; ctx.fillRect(0, 0, this.W, h);
    ctx.strokeStyle = c.rule2; ctx.beginPath(); ctx.moveTo(0, h - .5); ctx.lineTo(this.W, h - .5); ctx.stroke();
    ctx.font = `400 10.5px ${c.mono}`; ctx.textBaseline = 'middle'; ctx.fillStyle = c.ink3;
    const step = ticks.length > 1 ? ticks[1] - ticks[0] : 1;
    for (const t of ticks) {
      const x = this.x(t);
      if (x < this.plotX - 2) continue;
      ctx.fillRect(Math.round(x), h - 5, 1, 4);
      const s = fmtRel(t - this.model.t0, step);
      if (x + 3 + ctx.measureText(s).width < this.W - 2) ctx.fillText(s, x + 3, h / 2 - 1);  // no clipped end label
    }
    ctx.fillStyle = c.ink2; ctx.font = `500 10px ${c.mono}`;
    ctx.fillText(this.opts.compact || this.W < 600 ? 'rt, s' : 'rt, s from first record', 8, h / 2 - 1);
    // cited records on the axis
    ctx.fillStyle = c.crit;
    for (const [id] of this.model.cited) {
      const hit = this.model.itemOf.get(id); if (!hit) continue;
      const x = this.x(hit.it.t); if (x < this.plotX || x > this.W) continue;
      ctx.beginPath(); ctx.moveTo(x - 4, h - 1); ctx.lineTo(x + 4, h - 1); ctx.lineTo(x, h - 7); ctx.closePath(); ctx.fill();
    }
  }

  drawScan() {
    const { ctx, c } = this; const x = Math.round(this.x(this.scan)) + .5;
    ctx.fillStyle = c.accent; ctx.globalAlpha = .07;
    ctx.fillRect(this.plotX, this.opts.axisH, Math.max(0, x - this.plotX), this.H);
    ctx.globalAlpha = 1; ctx.strokeStyle = c.accent; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, this.H); ctx.stroke(); ctx.lineWidth = 1;
  }

  // queue a lane label: own = index of the bar it sits inside, owner = the mark it names (never a collision)
  lab(s, x, y, color, maxW, own = null, owner = null) {
    if (s) this._lane.cands.push({ s, x, color, maxW, own, owner });
  }

  fitText(s, maxW) {
    const { ctx } = this; let str = String(s);
    if (ctx.measureText(str).width > maxW) {
      while (str.length > 1 && ctx.measureText(str + '…').width > maxW) str = str.slice(0, -1);
      str += '…';
    }
    return str.length > 3 || str === String(s) ? str : '';  // never a stub like 'r…'
  }

  text(s, x, y, color, maxW, size) {
    if (!s || maxW < 14) return 0;
    const { ctx, c } = this;
    ctx.font = `400 ${size || 10.5}px ${c.mono}`; ctx.fillStyle = color; ctx.textBaseline = 'middle';
    let str = String(s);
    if (ctx.measureText(str).width > maxW) {
      while (str.length > 1 && ctx.measureText(str + '…').width > maxW) str = str.slice(0, -1);
      str += '…';
    }
    ctx.fillText(str, x, y + .5);
    return ctx.measureText(str).width;
  }

  ticks() {
    const span = this.v1 - this.v0;
    const target = Math.max(3, Math.floor(this.plotW / (this.plotW < 420 ? 64 : 110)));  // three labels even at 360 px
    const raw = span / target;
    const p = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 5, 10].map(m => m * p).find(s => s >= raw) || p * 10;
    const base = this.model.t0;
    const out = [];
    for (let t = Math.ceil((this.v0 - base) / step) * step; base + t <= this.v1; t += step) out.push(base + t);
    return out;
  }

  // --------------------------------------------------------------------------------------------------------
  hitTest(px, py) {
    if (!this.model || px < this.plotX - 4 || py < this.opts.axisH) return null;
    const y = py - this.opts.axisH + this.scrollY;
    const row = this.rows.find(r => y >= r.y && y < r.y + r.h);
    if (!row || row.lane.kind === 'group') return null;
    const items = row.lane.items;
    const t = this.t(px);
    let best = null, bd = 9;
    let i = Math.max(0, bisect(items, t - row.lane.maxDur - (this.v1 - this.v0) * 0.02) - 1);
    const tMax = this.t(px + 10);
    for (; i < items.length && items[i].t <= tMax; i++) {
      const it = items[i];
      if (!this.itemOn(it)) continue;
      const x = this.x(it.t);
      let d;
      if (it.shape === 'span' || it.shape === 'seg') { const x2 = Math.max(x + 2, this.x(it.t2)); d = px >= x - 2 && px <= x2 + 2 ? 0.5 : Math.min(Math.abs(px - x), Math.abs(px - x2)); }
      else d = Math.abs(px - x);
      if (d < bd || (d === bd && this.model.cited.has(it.rec.id))) { bd = d; best = it; }
    }
    return best ? best.rec.id : null;
  }

  laneRecords(lane) { return lane.items.filter(it => this.itemOn(it)); }
}

function roundRect(ctx, x, y, w, h, r) {
  r = Math.min(r, w / 2, h / 2);
  ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); ctx.fill();
}

export function fmtRel(dt, step = 1) {
  const a = Math.abs(step);
  if (a < 1e-4) return (dt * 1e3).toFixed(Math.max(0, Math.ceil(-Math.log10(a * 1e3) - 1e-9))) + ' ms';
  return dt.toFixed(Math.max(0, Math.ceil(-Math.log10(a) - 1e-9))) + ' s';
}

export function fmtSpan(s) {
  if (s < 1e-3) return (s * 1e6).toPrecision(3) + ' µs';
  if (s < 1) return (s * 1e3).toPrecision(3) + ' ms';
  return s.toPrecision(s < 100 ? 3 : 4) + ' s';
}

export function fmtT(dt) {
  if (Math.abs(dt) < 1) return '+' + (dt * 1e3).toFixed(3) + ' ms';
  return '+' + dt.toFixed(6) + ' s';
}
