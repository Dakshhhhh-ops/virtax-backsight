// Module web worker: Pyodide running the repository's own Python (copied byte for byte into py/ at build).
let py = null;
let cfg = null;

const post = (m) => self.postMessage(m);
const progress = (stage, detail) => post({ type: 'progress', stage, detail });

async function init(msg) {
  cfg = msg;
  const t0 = performance.now();
  progress('runtime', `Downloading the Python runtime (Pyodide ${cfg.py.pyodide}) from cdn.jsdelivr.net. First time only; the browser caches it.`);
  const { loadPyodide } = await import(cfg.py.pyodide_url + 'pyodide.mjs');
  py = await loadPyodide({ indexURL: cfg.py.pyodide_url, stdout: (s) => post({ type: 'stdout', text: s }), stderr: (s) => post({ type: 'stdout', text: s }) });
  progress('packages', 'Loading pyyaml (reads prereg/prereg.yaml).');
  await py.loadPackage(['pyyaml']);
  const code = cfg.py.files.filter((f) => !f.lazy);
  progress('sources', `Fetching ${code.length} repository files (checker/, store/, stats/, tests/, prereg/).`);
  await fetchInto(code);
  py.runPython(`
import sys, os
os.chdir('/repo')
for p in ('/repo', '/repo/tests'):
    if p not in sys.path:
        sys.path.insert(0, p)
`);
  return { seconds: (performance.now() - t0) / 1000, python: py.runPython('import sys; sys.version.split()[0]') };
}

// repository files into /repo, each checked against the sha256 the build recorded
async function fetchInto(list) {
  const files = await Promise.all(list.map(async (f) => {
    const r = await fetch(cfg.base + 'py/' + f.path);
    if (!r.ok) throw new Error(`py/${f.path}: HTTP ${r.status}`);
    const buf = new Uint8Array(await r.arrayBuffer());
    const h = await crypto.subtle.digest('SHA-256', buf);
    const hex = [...new Uint8Array(h)].map((b) => b.toString(16).padStart(2, '0')).join('');
    if (hex !== f.sha256) throw new Error(`py/${f.path}: content differs from the build manifest`);
    return [f.path, buf];
  }));
  for (const [path, buf] of files) {
    const dir = '/repo/' + path.split('/').slice(0, -1).join('/');
    py.FS.mkdirTree(dir);
    py.FS.writeFile('/repo/' + path, buf);
  }
}

let lazyDone = false;

async function check({ jsonl, env }) {
  py.FS.mkdirTree('/work');
  py.FS.writeFile('/work/h.jsonl', jsonl);
  const hasEnv = env != null;
  if (hasEnv) py.FS.writeFile('/work/h.env.json', env);
  else { try { py.FS.unlink('/work/h.env.json'); } catch (e) { /* none */ } }
  py.globals.set('HAS_ENV', hasEnv);
  const out = py.runPython(`
import json, time, yaml
import checker
from store import history
with open('/repo/prereg/prereg.yaml', encoding='utf-8') as f:
    params = yaml.safe_load(f)
t = time.perf_counter()
h = history.fix_lineage(history.read_history('/work/h.jsonl'))
env = history.read_env('/work/h.jsonl') if HAS_ENV else {}
v = checker.check(h, env, env.get('params') or params)  # as store.history.verify: the params the trial was checked with
json.dumps({"violations": v, "records": len(h), "seconds": time.perf_counter() - t, "clauses": len(checker.CLAUSES) - len(checker.EMPTY)})
`);
  return JSON.parse(out);
}

async function tests({ files, pip, scipy }) {
  const lazy = cfg.py.files.filter((f) => f.lazy);
  if (!lazyDone && lazy.length) {
    const mb = lazy.reduce((a, f) => a + f.bytes, 0) / 2 ** 20;
    progress('data', `Fetching ${lazy.length} test data files (results/samples/, ${mb.toFixed(1)} MB).`);
    await fetchInto(lazy); lazyDone = true;
  }
  progress('pytest', scipy ? 'Loading pytest and SciPy.' : 'Loading pytest.');
  await py.loadPackage(scipy ? ['pytest', 'scipy'] : ['pytest']);
  if (files.some((f) => f.endsWith('test_property.py'))) {
    progress('pip', `Installing ${pip.join(', ')} from PyPI (pure-Python wheels).`);
    await py.loadPackage(['micropip']);
    const micropip = py.pyimport('micropip');
    await micropip.install(pip);
  }
  progress('running', `Running pytest on ${files.length} file${files.length > 1 ? 's' : ''}.`);
  self.report = (s) => post({ type: 'test', ...JSON.parse(s) });
  py.globals.set('FILES', py.toPy(files));
  const out = py.runPython(`
import json, time, pytest, js
class _Reporter:
    def pytest_runtest_logreport(self, report):
        if report.when == 'call' or (report.when == 'setup' and report.outcome != 'passed'):
            js.report(json.dumps({"nodeid": report.nodeid, "outcome": report.outcome,
                                  "seconds": round(report.duration, 4),
                                  "longrepr": str(report.longrepr)[-3000:] if report.failed else None,
                                  "reason": report.longrepr[2] if report.skipped and isinstance(report.longrepr, tuple) else None}))
t = time.perf_counter()
code = pytest.main(["-q", "-p", "no:cacheprovider", "-o", "console_output_style=classic", *FILES], plugins=[_Reporter()])
json.dumps({"exit": int(code), "seconds": time.perf_counter() - t})
`);
  return JSON.parse(out);
}

async function mutation() {
  const path = '/repo/results/tables/mutation_score.json';
  const committed = new TextDecoder().decode(py.FS.readFile(path));
  const res = await tests({ files: ['tests/test_mutation.py'], pip: [] });
  const produced = new TextDecoder().decode(py.FS.readFile(path));
  py.FS.writeFile(path, committed);
  return { ...res, committed, produced };
}

self.onmessage = async (e) => {
  const { id, type } = e.data;
  try {
    let result;
    if (type === 'init') result = await init(e.data);
    else if (type === 'check') result = await check(e.data);
    else if (type === 'tests') result = await tests(e.data);
    else if (type === 'mutation') result = await mutation();
    else throw new Error('unknown request ' + type);
    post({ type: 'done', id, result });
  } catch (err) {
    post({ type: 'error', id, message: String((err && err.message) || err) });
  }
};
