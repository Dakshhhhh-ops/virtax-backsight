// Screenshots of the LIVE site for the storyboard stills (the film itself uses capture.mjs takes).
// node video/grab_site.mjs            -> video/grabs/*.png (gitignored)
import { chromium } from '../site/node_modules/playwright/index.mjs';
import { mkdirSync } from 'node:fs';

const BASE = 'https://dakshhhhh-ops.github.io/virtax-backsight/';
const OUT = new URL('./grabs/', import.meta.url).pathname.replace(/^\/(\w:)/, '$1');
mkdirSync(OUT, { recursive: true });

const only = process.argv.slice(2);
const shots = [
  { name: 'index-full', url: '', full: true },
  { name: 'pipe', url: '', el: '#h-pipe', section: true },
  { name: 'results-s1', url: 'results.html', el: '#h-s1', section: true },
  { name: 'results-full', url: 'results.html', full: true },
  { name: 'viewer-violation', url: 'viewer.html#s=real-2058-P-0.1.20-13275012211763023420-r53160528295', wait: 6000 },
  { name: 'viewer-default', url: 'viewer.html', wait: 4000 },
  { name: 'run-idle', url: 'run.html', el: '#h-mut', section: true },
  { name: 'run-running', url: 'run.html', el: '#h-mut', section: true, running: true },
  { name: 'run-mutation', url: 'run.html', el: '#h-mut', section: true, mutation: true },
];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1536, height: 864 }, deviceScaleFactor: 1.25 });
for (const s of shots.filter(s => !only.length || only.includes(s.name))) {
  await page.goto(BASE + s.url, { waitUntil: 'networkidle' });
  await page.waitForTimeout(s.wait || 1500);
  if (s.running) { await page.click('[data-run-mutation]'); await page.waitForTimeout(4000); }
  if (s.mutation) {
    await page.click('[data-run-mutation]');
    // the in-browser run takes a minute or two; wait for its result line
    await page.waitForSelector('[data-mut-out] .okbox, [data-mut-out] .errbox', { timeout: 600000 });
  }
  if (s.section) {
    const box = await page.locator(s.el).evaluateHandle(h => h.closest('section') || h.parentElement);
    await box.asElement().scrollIntoViewIfNeeded();
    await box.asElement().screenshot({ path: OUT + s.name + '.png' });
  } else {
    await page.screenshot({ path: OUT + s.name + '.png', fullPage: !!s.full });
  }
  console.log('ok', s.name);
}
await browser.close();
