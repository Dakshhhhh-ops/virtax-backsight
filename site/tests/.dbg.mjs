import { chromium } from 'playwright';
const b = await chromium.launch(); const ctx = await b.newContext({ viewport: { width: 412, height: 823 } }); const p = await ctx.newPage();
await p.addInitScript(() => { window.__c = [];
  const P = CanvasRenderingContext2D.prototype;
  for (const m of Object.getOwnPropertyNames(P)) { const d = Object.getOwnPropertyDescriptor(P, m); if (typeof d.value !== 'function') continue;
    const o = d.value; P[m] = function (...a) { const t = performance.now(); const r = o.apply(this, a); const x = performance.now() - t; if (x > 3) window.__c.push([m, Math.round(t), Math.round(x)]); return r; }; }
  const g = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (...a) { const t = performance.now(); const r = g.apply(this, a); window.__c.push(['getContext', Math.round(t), Math.round(performance.now() - t), JSON.stringify(a[1] || {})]); return r; };
  for (const k of ['width', 'height']) { const d = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, k); Object.defineProperty(HTMLCanvasElement.prototype, k, { get: d.get, set(v) { const t = performance.now(); d.set.call(this, v); const x = performance.now() - t; if (x > 3) window.__c.push(['set ' + k, Math.round(t), Math.round(x)]); } }); }
});
await p.goto('http://127.0.0.1:8765/index.html'); await p.waitForTimeout(3000);
console.log(await p.evaluate(() => window.__c));
await b.close();
