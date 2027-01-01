// One Pyodide worker per page, with honest progress and a clear failure message.
import { siteData } from './common.js';

const INIT_TIMEOUT_S = 180;
let worker = null, ready = null, seq = 0, readyText = '';
const pending = new Map();
const listeners = new Set();
export const state = { phase: 'idle', text: '', started: 0, info: null, error: null };

function emit(patch) { Object.assign(state, patch); for (const f of listeners) f(state); }
export function onStatus(f) { listeners.add(f); f(state); return () => listeners.delete(f); }

function call(type, payload = {}, onEvent) {
  const id = ++seq;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject, onEvent });
    worker.postMessage({ id, type, ...payload });
  });
}

function reset(message) {
  if (worker) worker.terminate();
  worker = null; ready = null;
  for (const p of pending.values()) p.reject(new Error(message));
  pending.clear();
}

export function ensurePython() {
  if (ready) return ready;
  ready = (async () => {
    const site = await siteData();
    emit({ phase: 'loading', text: 'Starting the Python worker.', started: performance.now(), error: null });
    worker = new Worker('js/pyworker.js', { type: 'module' });
    let current = null;
    worker.onmessage = (e) => {
      const m = e.data;
      if (m.type === 'progress') { emit({ phase: state.phase === 'ready' ? 'busy' : 'loading', text: m.detail, stage: m.stage }); return; }
      if (m.type === 'stdout' || m.type === 'test') { for (const p of pending.values()) p.onEvent && p.onEvent(m); return; }
      const p = pending.get(m.id);
      if (!p) return;
      pending.delete(m.id);
      m.type === 'done' ? p.resolve(m.result) : p.reject(new Error(m.message));
    };
    worker.onerror = (e) => { reset(`The Python worker stopped: ${e.message || 'script error'}.`); };
    const base = new URL('.', location.href).href;
    const timer = new Promise((_, rej) => { current = setTimeout(() => rej(new Error(`The Python runtime did not load within ${INIT_TIMEOUT_S} s.`)), INIT_TIMEOUT_S * 1000); });
    try {
      const info = await Promise.race([call('init', { base, py: site.py }), timer]);
      clearTimeout(current);
      readyText = `Python ${info.python} ready (Pyodide ${site.py.pyodide}), loaded in ${info.seconds.toFixed(1)} s. ${site.py.files.filter(f => !f.lazy).length} repository files verified against the build manifest.`;
      emit({ phase: 'ready', text: readyText, info });
      return info;
    } catch (err) {
      clearTimeout(current);
      const msg = String(err.message || err);
      const net = /fetch|network|Failed|import|load/i.test(msg);
      reset(msg);
      emit({ phase: 'error', error: msg, text: `Python could not start: ${msg}${net ? ' The runtime comes from cdn.jsdelivr.net; a network filter or an offline connection blocks it.' : ''} Press a Run button to try again.` });
      throw err;
    }
  })();
  return ready;
}

export async function run(type, payload, onEvent) {
  await ensurePython();
  emit({ phase: 'busy' });
  try {
    return await call(type, payload, onEvent);
  } finally {
    if (state.phase !== 'error') emit({ phase: 'ready', text: readyText });
  }
}
