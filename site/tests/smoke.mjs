// Smoke test of the built site (site/_site): every page, every link, every sample, the Pyodide checker and tests.
// Fails on any console error, page error, failed request or broken link.
//   node tests/smoke.mjs [--dir _site] [--no-python] [--shots DIR] [--slow4g] [--mutation]
import { chromium } from 'playwright';
import http from 'node:http';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const args = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf(k); return i < 0 ? d : (args[i + 1] && !args[i + 1].startsWith('--') ? args[i + 1] : true); };
const here = path.dirname(fileURLToPath(import.meta.url));
const dir = path.resolve(here, '..', opt('--dir', '_site'));
const python = !args.includes('--no-python');
const shots = opt('--shots', null);
const slow = args.includes('--slow4g');  // Lighthouse's mobile profile: 150 ms RTT, 1.6 Mbps down, 750 kbps up, CPU 4x

const TYPES = { '.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript', '.json': 'application/json', '.jsonl': 'application/json',
  '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.py': 'text/plain; charset=utf-8', '.yaml': 'text/plain; charset=utf-8', '.txt': 'text/plain', '.gz': 'application/gzip' };
const server = http.createServer(async (req, res) => {
  const u = new URL(req.url, 'http://x');
  let p = path.join(dir, decodeURIComponent(u.pathname));
  if (!p.startsWith(dir)) { res.writeHead(403).end(); return; }
  try {
    if ((await fs.stat(p)).isDirectory()) p = path.join(p, 'index.html');
    const body = await fs.readFile(p);
    res.writeHead(200, { 'content-type': TYPES[path.extname(p)] || 'application/octet-stream' }).end(body);
  } catch { res.writeHead(404, { 'content-type': 'text/html' }).end(await fs.readFile(path.join(dir, '404.html')).catch(() => 'not found')); }
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const base = `http://127.0.0.1:${server.address().port}/`;

const problems = [];
const fail = (where, what) => { problems.push(`${where}: ${what}`); console.log(`  FAIL ${where}: ${what}`); };

// the viewer's detail formatter on the checker's known string forms
{
  const { fmtDetail } = await import(new URL('../src/js/detail.js', import.meta.url));
  for (const [raw, want] of [
    ["copy ('mA', 'L0', '18f6a7906d58259e'): mono went back 1 ns", 'copy mA · L0 · 18f6a790…: mono went back 1 ns'],
    ["mB received the reply to ['mA']'s echo request", "mB received the reply to mA's echo request"],
    ['fresh blocks not zero: [22, 23]', 'fresh blocks not zero: 22, 23'],
    ['machine mA switched w0->w1 with no completed move', 'machine mA switched w0 → w1 with no completed move'],
    ['pool usage 8657043457 not within 67108864.0 of baseline', 'pool usage 8657043457 not within 67108864 of baseline'],
    ['guest clock ran 0.204986 s across a suspension', 'guest clock ran 0.204986 s across a suspension'],
  ]) if (fmtDetail(raw) !== want) fail('fmtDetail', `${raw} -> ${fmtDetail(raw)}`);
}
const browser = await chromium.launch();

async function newPage(opts = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...opts });
  const page = await ctx.newPage();
  if (slow) {
    const cdp = await ctx.newCDPSession(page);
    await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 150, downloadThroughput: 1.6e6 / 8, uploadThroughput: 750e3 / 8 });
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 });
  }
  const where = () => new URL(page.url()).pathname.split('/').pop() || 'index.html';
  page.on('console', m => { if (m.type() === 'error') fail(where(), 'console: ' + m.text()); });
  page.on('pageerror', e => fail(where(), 'page error: ' + e.message));
  // ERR_ABORTED is the test moving to the next page while a request is in flight (slow network), not a broken link:
  // a missing file is caught by the status check below
  page.on('requestfailed', r => { const e = r.failure() && r.failure().errorText; if (!r.url().startsWith('blob:') && e !== 'net::ERR_ABORTED') fail(where(), `request failed: ${r.url()} ${e}`); });
  page.on('response', r => { if (r.status() >= 400 && r.url().startsWith(base)) fail(where(), `HTTP ${r.status()} ${r.url()}`); });
  return { ctx, page };
}

const pages = ['index.html', 'results.html', 'viewer.html', 'run.html'];
const { ctx, page } = await newPage();
const links = new Set();
for (const p of pages) {
  console.log('page', p);
  await page.goto(base + p, { waitUntil: 'networkidle' });
  const title = await page.title();
  if (!title) fail(p, 'no <title>');
  const h1 = await page.locator('h1').count();
  if (h1 !== 1) fail(p, `${h1} h1 elements`);
  const text = await page.locator('body').innerText();
  for (const bad of [/lorem ipsum/i, /\bTODO\b/, /coming soon/i, /placeholder/i, /\bundefined\b/, /\bNaN\b/, /\[object Object\]/]) if (bad.test(text)) fail(p, `page text matches ${bad}`);
  for (const h of await page.$$eval('a[href]', as => as.map(a => a.href))) links.add(h);
  if (shots) await page.screenshot({ path: path.join(shots, `desktop-${p.replace('.html', '')}.png`), fullPage: p !== 'viewer.html' });
}

// local links must resolve; anchors must exist
for (const l of links) {
  const u = new URL(l);
  if (u.origin + '/' !== base || u.protocol === 'mailto:') continue;
  const file = u.pathname.split('/').pop() || 'index.html';
  const r = await page.request.get(u.origin + u.pathname);
  if (r.status() !== 200) { fail('links', `${l} -> HTTP ${r.status()}`); continue; }
  if (u.hash && file.endsWith('.html') && !u.hash.includes('=')) {
    await page.goto(u.href, { waitUntil: 'networkidle' });
    if (!(await page.locator(u.hash.replace(/([:.'])/g, '\\$1')).count())) fail('links', `${l}: no element ${u.hash}`);
  }
}
// links into this repository on GitHub must name files that exist at this commit (checked on disk: GitHub rate-limits)
const repoRoot = path.resolve(here, '..', '..');
for (const l of links) {
  const m = l.match(/github\.com\/[^/]+\/virtax-backsight\/(?:blob|tree)\/[^/]+\/([^#?]+)/);
  if (!m) continue;
  try { await fs.stat(path.join(repoRoot, decodeURIComponent(m[1]))); } catch { fail('links', `${l}: ${m[1]} is not in the repository`); }
}

// viewer: every sample loads, draws, lists its verdict; a record can be selected by keyboard
console.log('viewer samples');
await page.goto(base + 'viewer.html', { waitUntil: 'networkidle' });
const ids = await page.$$eval('[data-sample] option', os => os.filter(o => !o.disabled && o.value).map(o => o.value));
if (!ids.length) fail('viewer', 'no samples');
for (const id of ids) {
  const t0 = Date.now();
  await page.selectOption('[data-sample]', id);
  await page.waitForFunction((id) => location.hash.includes('s=' + id), id, { timeout: 15000 }).catch(() => fail('viewer', `${id}: hash not set`));
  await page.waitForTimeout(200);
  const verdict = await page.locator('[data-verdict]').innerText();
  if (!/violation|No violations/.test(verdict)) fail('viewer', `${id}: no verdict shown`);
  const ms = Date.now() - t0;
  await page.locator('[data-stage]').focus();
  await page.keyboard.press('ArrowRight');
  const insp = await page.locator('[data-inspect]').innerText();
  if (!/id\s/.test(insp)) fail('viewer', `${id}: keyboard selection shows no record`);
  // interaction cost on the largest sample
  const frame = await page.evaluate(async () => {
    const st = document.querySelector('[data-stage]'), r = st.getBoundingClientRect();
    const t = performance.now();
    for (let i = 0; i < 20; i++) st.dispatchEvent(new WheelEvent('wheel', { deltaY: -60, ctrlKey: true, clientX: r.left + r.width / 2, clientY: r.top + 100, bubbles: true, cancelable: true }));
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    return performance.now() - t;
  });
  console.log(`  ${id}: loaded in ${ms} ms, 20 zoom steps ${frame.toFixed(0)} ms`);
  const vs = await page.locator('.vlist button').count();
  if (vs) {
    await page.locator('.vlist button').first().click();
    if (!(await page.locator('.stmt pre').count())) fail('viewer', `${id}: violation without its formal statement`);
  }
  if (shots && (id === 'contract-lost-write' || id === 'model-long' || id.startsWith('probe'))) await page.screenshot({ path: path.join(shots, `desktop-viewer-${id}.png`) });
}
// permalink to a record
const rid = await page.evaluate(() => new URLSearchParams(location.hash.slice(1)).get('r'));
if (rid) {
  const { page: p2, ctx: c2 } = await newPage();
  await p2.goto(base + 'viewer.html' + (await page.evaluate(() => location.hash)), { waitUntil: 'networkidle' });
  await p2.waitForTimeout(300);
  if (!(await p2.locator('[data-inspect]').innerText()).includes(rid)) fail('viewer', 'permalink does not open the record');
  await c2.close();
}
// table view
await page.click('[data-view-table]');
if (!(await page.locator('[data-table] tbody tr').count())) fail('viewer', 'table view empty');
await page.click('[data-view-table]');

if (python) {
  console.log('python in the browser');
  await page.goto(base + 'run.html', { waitUntil: 'networkidle' });
  await page.selectOption('[data-run-sample]', 'contract-lost-write').catch(() => page.selectOption('[data-run-sample]', { index: 0 }));
  const t = Date.now();
  await page.click('[data-run-check]');
  await page.waitForSelector('[data-check-out] .okbox, [data-check-out] .errbox', { timeout: 240000 });
  const out = await page.locator('[data-check-out]').innerText();
  console.log('  check:', out.split('\n')[0], `(${((Date.now() - t) / 1000).toFixed(1)} s incl. runtime)`);
  if (!/Identical to the verdict computed at build/.test(out)) fail('run', 'browser verdict differs from the build verdict: ' + out.slice(0, 300));
  await page.click('[data-run-tests]');
  await page.waitForFunction(() => /pytest exit/.test(document.querySelector('[data-tcount]').textContent) || document.querySelector('[data-tcount] .errbox'), null, { timeout: 300000 });
  const tc = await page.locator('[data-tcount]').innerText();
  console.log('  tests:', tc);
  if (!/ 0 failed .*pytest exit 0/.test(tc)) fail('run', 'tests: ' + tc);
  for (const t of await page.locator('[data-tlist] li.failed').allInnerTexts()) console.log('  ' + t.replace(/\s+/g, ' '));
  if (shots) await page.screenshot({ path: path.join(shots, 'desktop-run-done.png'), fullPage: true });
  if (args.includes('--mutation')) {
    await page.click('[data-run-mutation]');
    await page.waitForSelector('[data-mut-out] .okbox, [data-mut-out] .errbox', { timeout: 600000 });
    const mo = await page.locator('[data-mut-out]').innerText();
    console.log('  mutation:', mo.split('\n').slice(0, 2).join(' | '));
    if (!/identical to the committed/.test(mo)) fail('run', 'mutation: ' + mo.slice(0, 300));
  }
}

// mobile and dark: every page renders without horizontal overflow
const { ctx: mctx, page: m } = await newPage({ viewport: { width: 360, height: 780 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark' });
for (const p of pages) {
  await m.goto(base + p, { waitUntil: 'networkidle' });
  await m.waitForTimeout(p === 'index.html' ? 3200 : 300);
  const over = await m.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  if (over > 1) fail(p, `mobile: ${over}px horizontal overflow`);
  if (shots) await m.screenshot({ path: path.join(shots, `mobile-dark-${p.replace('.html', '')}.png`), fullPage: p !== 'viewer.html' });
}
await mctx.close();
await ctx.close();
await browser.close();
server.close();
if (problems.length) { console.log(`\n${problems.length} problem(s)`); process.exit(1); }
console.log('\nsmoke: all pages, links and samples OK');
