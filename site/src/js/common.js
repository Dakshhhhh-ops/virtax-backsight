// Theme switch (auto -> light -> dark), shared data loader.
const root = document.documentElement;
const btn = document.querySelector('[data-theme-btn]');
const ORDER = ['auto', 'light', 'dark'];

function current() { return root.dataset.theme || 'auto'; }
function label() {
  if (!btn) return;
  const t = current();
  btn.querySelector('[data-theme-label]').textContent = t === 'auto' ? 'Auto' : t === 'light' ? 'Light' : 'Dark';
  btn.title = `Colour theme: ${t === 'auto' ? 'Auto follows your system' : t}. Press to change.`;
}
btn && btn.addEventListener('click', () => {
  const next = ORDER[(ORDER.indexOf(current()) + 1) % ORDER.length];
  if (next === 'auto') delete root.dataset.theme; else root.dataset.theme = next;
  try { next === 'auto' ? localStorage.removeItem('bs-theme') : localStorage.setItem('bs-theme', next); } catch (e) { /* private mode */ }
  label();
  window.dispatchEvent(new CustomEvent('bs-theme'));
});
label();
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => window.dispatchEvent(new CustomEvent('bs-theme')));

let sitePromise = null;
export function siteData() {
  if (!sitePromise) sitePromise = fetch('data/site.json').then(r => {
    if (!r.ok) throw new Error(`data/site.json: HTTP ${r.status}`);
    return r.json();
  });
  return sitePromise;
}

export async function fetchText(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return url.endsWith('.gz') ? blobText(await r.blob()) : r.text();
}

// A history file as text: finalized histories (.jsonl.gz) are inflated here, by the gzip magic bytes, not the name,
// so a server that already sent them with Content-Encoding: gzip also works.
export async function blobText(blob) {
  const head = new Uint8Array(await blob.slice(0, 2).arrayBuffer());
  if (head[0] !== 0x1f || head[1] !== 0x8b) return blob.text();
  if (typeof DecompressionStream === 'undefined') throw new Error('this browser cannot inflate .gz files; unzip it first (gunzip)');
  return new Response(blob.stream().pipeThrough(new DecompressionStream('gzip'))).text();
}

export function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return e;
}

export const reducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

// JSON with sorted keys, to compare verdicts produced by different serialisers
export function canonical(v) {
  if (Array.isArray(v)) return '[' + v.map(canonical).join(',') + ']';
  if (v && typeof v === 'object') return '{' + Object.keys(v).sort().map(k => JSON.stringify(k) + ':' + canonical(v[k])).join(',') + '}';
  return JSON.stringify(v);
}

// A checker detail string for people: Python reprs of keys and lists become plain text, long hex ids are shortened.
// The checker's exact words stay available as the element's title.
export function fmtDetail(s) {
  const item = (x) => { x = x.trim().replace(/^'(.*)'$/, '$1'); return /^[0-9a-f]{12,}$/.test(x) ? x.slice(0, 8) + '…' : x; };
  return String(s)
    .replace(/[([]((?:'[^']*'|\d+)(?:, (?:'[^']*'|\d+))*)[)\]]/g, (m, body, off, all) => {
      const parts = body.split(', ').map(item);
      return parts.join(/^\d/.test(body) ? ', ' : ' · ');
    })
    .replace(/->/g, ' → ');
}
