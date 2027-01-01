// Overview figure: a real sample history drawn by the viewer's engine; one scan sweeps it and stops on the
// record the checker cites. Reduced motion shows the final frame.
import { siteData, fetchText, reducedMotion } from './common.js';
import { Timeline, buildModel, parseJSONL } from './timeline.js';

const box = document.querySelector('[data-hero]');
if (box) start().catch((e) => { box.classList.add('hero-fail'); console.warn('hero figure:', e); });

async function start() {
  const site = await siteData();
  const meta = site.samples.find(s => s.id === box.dataset.sample) || site.samples.find(s => s.kind === 'synthetic' && s.violations.length);
  if (!meta) return;
  const [text, envText] = await Promise.all([fetchText(meta.file), meta.env ? fetchText(meta.env) : null]);
  const model = buildModel(parseJSONL(text), envText ? JSON.parse(envText) : {}, meta.violations);
  const canvas = box.querySelector('canvas');
  const tl = new Timeline(canvas, { compact: true, labelW: 92, axisH: 22 });
  tl.hidden.add('harness');
  // no canvas work until the figure is near the screen: a page's first canvas draw starts the browser's GPU
  // canvas, which costs a long task (over a second where the GPU is software) that an unseen figure should not
  tl.paused = true;
  const near = new IntersectionObserver((es) => {
    if (!es.some(e => e.isIntersecting)) return;
    near.disconnect(); tl.paused = false; tl.draw();
  }, { rootMargin: '200px' });
  near.observe(box);
  tl.setModel(model);
  const v = meta.violations[0];
  const hit = v && model.itemOf.get(v.record_ids[0]);
  const call = box.querySelector('.hero-call');
  tl.layout();
  // show only what the story needs: fewer probe sublanes on small screens
  const resize = () => {
    tl.opts.labelW = box.clientWidth < 520 ? 80 : 92;
    box.style.height = Math.max(180, tl.contentH + tl.opts.axisH + (call ? call.offsetHeight || 64 : 0) + 22) + 'px';
    tl.resize(); place();
  };
  // the callout sits next to the record it describes
  const place = () => {
    if (!call || call.hidden || !hit) return;
    // below the lanes, where the violation's dashed line runs down to it
    const x = tl.x(hit.it.t), w = call.offsetWidth, W = box.clientWidth;
    call.style.left = Math.max(8, Math.min(W - w - 8, x - 24)) + 'px';
    call.style.top = (tl.opts.axisH + tl.contentH + 10) + 'px';
    box.style.height = (tl.opts.axisH + tl.contentH + call.offsetHeight + 22) + 'px';
  };
  resize();
  new ResizeObserver(resize).observe(box);
  window.addEventListener('bs-theme', () => { tl.readColors(); tl.draw(); });
  const cited = new Map(model.cited);
  const stopAt = hit ? hit.it.t : model.t1;
  const finish = () => {
    tl.scan = null; model.cited = cited; tl.focusViol = v ? 0 : null; if (hit) tl.selected = null;
    tl.draw(); if (call && v) { call.hidden = false; place(); }
  };
  if (reducedMotion() || !v) { finish(); return; }
  model.cited = new Map();
  const dur = 2400;
  const from = tl.v0;
  const io = new IntersectionObserver((es) => {
    if (!es[0].isIntersecting) return;
    io.disconnect();
    const begin = performance.now();
    const step = (now) => {
      const p = Math.min(1, (now - begin) / dur);
      tl.scan = from + (stopAt - from) * p;
      tl.draw();
      if (p < 1) requestAnimationFrame(step); else setTimeout(finish, 120);
    };
    requestAnimationFrame(step);
  }, { threshold: 0.15 });
  io.observe(box);
}
