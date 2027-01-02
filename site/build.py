"""Build the Backsight site into site/_site from the repository's own files.

    python site/build.py [--out site/_site] [--no-api]

Everything on the site that is a number or a verdict is computed here, at build time, from the repository:
results/ (gate, tables, raw trials), prereg/, the checker's docstrings, docs/, and sample histories produced by the
repository's own test builders. Nothing is hand-typed. The repository's modules are imported read-only.
The Python the browser runs (Pyodide) is copied byte for byte from checker/, store/, stats/, tests/ and prereg/.
"""
from __future__ import annotations

import argparse
import ast
import datetime
import glob
import gzip
import hashlib
import html
import inspect
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import types
import urllib.parse
import urllib.request

SITE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SITE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import yaml  # noqa: E402

import checker  # noqa: E402
from report import tables as T  # noqa: E402
from stats.intervals import clopper_pearson, wilson  # noqa: E402
from stats.power import holm_bars, min_q  # noqa: E402
from store import history as H  # noqa: E402

REPO = os.environ.get("GITHUB_REPOSITORY", "Dakshhhhh-ops/virtax-backsight")
GH = f"https://github.com/{REPO}"
BRANCH = os.environ.get("BACKSIGHT_BRANCH", "main")
PYODIDE = "314.0.8"
PYODIDE_URL = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE}/full/"


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def blob(path: str, line: int | None = None) -> str:
    return f"{GH}/blob/{BRANCH}/{path}" + (f"#L{line}" if line else "")


def run_url(run_id) -> str:
    return f"{GH}/actions/runs/{run_id}"


def sh(*args) -> str:
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.strip()


# --------------------------------------------------------------------------------------------------------------
# Markdown, the small subset the docs use inline
# --------------------------------------------------------------------------------------------------------------
def md_inline(s: str, base: str = "docs/") -> str:
    out, i = [], 0
    for m in re.finditer(r"`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\(([^)]+)\)", s):
        out.append(esc(s[i:m.start()]))
        if m.group(1) is not None:
            out.append(f"<code>{esc(m.group(1))}</code>")
        elif m.group(2) is not None:
            out.append(f"<strong>{md_inline(m.group(2), base)}</strong>")
        else:
            url = m.group(4)
            if not re.match(r"[a-z]+:", url):
                url = blob(os.path.normpath(os.path.join(base, url)).replace("\\", "/"))
            out.append(f'<a href="{esc(url)}">{md_inline(m.group(3), base)}</a>')
        i = m.end()
    out.append(esc(s[i:]))
    return "".join(out)


def md_block(md: str, base: str) -> str:
    """A committed results/tables/*.md file as HTML: its paragraphs, `## ` headings and pipe tables (the title dropped)."""
    out, para, rows = [], [], []

    def flush():
        if para:
            out.append(f"<p>{md_inline(' '.join(para), base)}</p>")
            para.clear()
        if rows:
            head, body = rows[0], [r for r in rows[2:]]
            cells = lambda r: [c.strip() for c in r.strip().strip("|").split("|")]  # noqa: E731
            out.append('<div class="tscroll"><table class="rt"><thead><tr>'
                       + "".join(f'<th scope="col">{md_inline(c, base)}</th>' for c in cells(head)) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{md_inline(c, base)}</td>" for c in cells(r)) + "</tr>" for r in body)
                       + "</tbody></table></div>")
            rows.clear()
    for line in md.split("\n"):
        if line.startswith("# "):
            continue
        if line.startswith("|"):
            if para:
                flush()
            rows.append(line)
        elif line.startswith("## "):
            flush()
            out.append(f"<h3>{md_inline(line[3:], base)}</h3>")
        elif line.strip():
            if rows:
                flush()
            para.append(line.strip())
        else:
            flush()
    flush()
    return "".join(out)


def read(path: str) -> str:
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def md_section(md: str, heading: str) -> str:
    """Body of the '## heading' section (up to the next heading of the same or higher level)."""
    m = re.search(rf"^(#+) {re.escape(heading)}\s*$", md, re.M)
    if not m:
        raise SystemExit(f"docs: heading {heading!r} not found")
    level = len(m.group(1))
    rest = md[m.end():]
    n = re.search(rf"^#{{1,{level}}} ", rest, re.M)
    return rest[: n.start()] if n else rest


def md_bullets(body: str) -> list[str]:
    """Top-level '- ' bullets of a markdown body, continuation lines joined."""
    out = []
    for line in body.split("\n"):
        if line.startswith("- "):
            out.append(line[2:].strip())
        elif line.startswith("  ") and out and line.strip():
            out[-1] += " " + line.strip()
    return out


# --------------------------------------------------------------------------------------------------------------
# Provenance: which commit and which workflow run each number came from
# --------------------------------------------------------------------------------------------------------------
RUN_RE = re.compile(r"\b(5\d{10})\b")
_runs_cache: dict[str, list] = {}


def api_token() -> str | None:
    t = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if t:
        return t
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def runs_for(sha: str, use_api: bool) -> list[dict]:
    """Workflow runs GitHub recorded for a commit (name, id, conclusion); [] when the API is not reachable."""
    if not use_api or not sha:
        return []
    if sha in _runs_cache:
        return _runs_cache[sha]
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/actions/runs?head_sha={sha}&per_page=30",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "backsight-site-build"})
    tok = api_token()
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.load(r)
        out = [{"name": x["name"], "id": x["id"], "conclusion": x.get("conclusion"), "event": x["event"]}
               for x in data.get("workflow_runs", [])]
    except Exception as e:  # noqa: BLE001 - provenance links are extra; the build says when they are missing
        print(f"note: no workflow runs for {sha[:7]} ({type(e).__name__}); provenance shows the commit only")
        out = []
    _runs_cache[sha] = out
    return out


def campaign_releases(use_api: bool) -> list[dict] | None:
    """GitHub releases named campaign-<stage> (full histories, scripts/publish-histories.sh); None if unknown."""
    if not use_api:
        return None
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases?per_page=50",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "backsight-site-build"})
    tok = api_token()
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.load(r)
    except Exception as e:  # noqa: BLE001 - the section says the list could not be read
        print(f"note: releases not read ({type(e).__name__})")
        return None
    return [{"tag": x["tag_name"], "url": x["html_url"], "date": (x.get("published_at") or "")[:10],
             "assets": len(x.get("assets", [])), "bytes": sum(a.get("size", 0) for a in x.get("assets", []))}
            for x in data if x.get("tag_name", "").startswith("campaign-") and not x.get("draft")]


def provenance(path: str, use_api: bool) -> dict | None:
    """Last commit that touched `path`, the run ids its message names, and the runs GitHub holds for it."""
    fmt = sh("git", "log", "-1", "--format=%H%x1f%s%x1f%cI%x1f%b", "--", path)
    if not fmt:
        return None
    sha, subject, date, body = (fmt.split("\x1f") + ["", "", ""])[:4]
    dirty = bool(sh("git", "status", "--porcelain", "--", path))
    return {"path": path, "sha": sha, "short": sha[:7], "subject": subject, "date": date[:10], "dirty": dirty,
            "named_runs": sorted(set(RUN_RE.findall(subject + " " + body))),
            "runs": [r for r in runs_for(sha, use_api) if r["name"] == "ci"]}


def prov_html(p: dict | None, what: str) -> str:
    if p is None:
        return f'<p class="prov">{esc(what)}: not in the repository yet.</p>'
    bits = []
    for r in p["named_runs"]:
        bits.append(f'from run <a href="{run_url(r)}"><code>{r}</code></a>')
    for r in p["runs"][:1]:
        bits.append(f'CI run <a href="{run_url(r["id"])}"><code>{r["id"]}</code></a> {esc(r["conclusion"] or "")}')
    return (f'<p class="prov"><span class="k">Source</span> <a href="{blob(p["path"])}"><code>{esc(p["path"])}</code></a>'
            + "".join(f" · {b}" for b in bits) + "</p>")


# --------------------------------------------------------------------------------------------------------------
# Clause statements from the checker's own docstrings
# --------------------------------------------------------------------------------------------------------------
CLAUSE_RE = re.compile(r"^(I\d[a-z]?'?)\s+(.*)$")


def clause_docs() -> dict:
    mods = []
    for fn in checker.CLAUSES:
        m = sys.modules[fn.__module__]
        if m not in mods:
            mods.append(m)
    out = {}
    for m in mods:
        doc = inspect.getdoc(m) or ""
        lines = doc.split("\n")
        title = lines[0].rstrip(".")
        pre, notes, cur = [], [], None
        for line in lines[1:]:
            c = CLAUSE_RE.match(line)
            if c:
                cur = c.group(1)
                out[cur] = {"id": cur, "module": m.__name__.replace(".", "/") + ".py", "group": title, "text": line}
            elif cur and (line.startswith(" ") or not line.strip()):
                out[cur]["text"] += "\n" + line
            elif cur:
                notes.append(line)
                cur = None
            else:
                pre.append(line)
        for c in out.values():
            if c["module"] == m.__name__.replace(".", "/") + ".py":
                c["text"] = c["text"].rstrip()
                c["context"] = "\n".join(pre).strip()
                c["notes"] = "\n".join(notes).strip()
    return out


def why_lines() -> dict:
    """method.md section 3: for each '- **Ixx** statement' bullet, the first plain-words line under it
    (or the bullet's own statement when it has none)."""
    body = md_section(read("docs/method.md"), "3. The invariants")
    out, cur, seen = {}, None, False
    for line in body.split("\n"):
        m = re.match(r"- \*\*(I\d[a-z]?'?)\*\*\s*(.*)", line)
        if m:
            cur, seen = m.group(1), False
            out[cur] = m.group(2).strip()
        elif cur and not seen and line.startswith("  ") and line.strip() and not line.strip().startswith("- "):
            out[cur], seen = line.strip(), True
        elif line.strip() and not line.startswith("  "):
            cur = None
    return out


# --------------------------------------------------------------------------------------------------------------
# Results, from results/ and prereg/ through report/tables.py's own functions
# --------------------------------------------------------------------------------------------------------------
def md_table(md: str) -> list[dict]:
    rows = [l for l in md.split("\n") if l.startswith("|")]
    if len(rows) < 2:
        return []
    head = [c.strip() for c in rows[0].strip("|").split("|")]
    return [dict(zip(head, [c.strip() for c in r.strip("|").split("|")])) for r in rows[2:]]


def md_lines(md: str) -> list[str]:
    return [l for l in md.split("\n") if l.strip() and not l.startswith("|") and not l.startswith("#")]


def results_data() -> dict:
    tables = T.build(ROOT)  # the same text the README and results/tables/*.md carry
    readme_block = tables.pop(T.README)
    gt = {r["row"]: r for r in T._yaml(os.path.join(ROOT, "prereg", "ground_truth.yaml"))["rows"]}
    s1 = T._yaml(os.path.join(ROOT, "prereg", "s1.yaml"))
    sel = T._yaml(os.path.join(ROOT, "prereg", "s1_selection.yaml")) or {}
    n1 = (s1 or {}).get("n", sel.get("S1", {}).get("n_per_arm", 50))
    gate_raw = json.loads(read("results/gate/gate.json")) if os.path.exists(os.path.join(ROOT, "results/gate/gate.json")) else None

    def arm(row, a, rel, step="S1", n=None):
        r = gt[row]
        c = T.counts(ROOT, row, a, rel, T.clauses_of(r), n=n, step=step)
        valid, hits = T.outcomes(ROOT, row, a, rel, T.clauses_of(r))
        c["cells"] = [{"seed": s, "valid": v, "hit": bool(hits.get(s))} for s, v in valid.items()]
        c["wilson"] = wilson(c["x"], c["n"]) if c["n"] else None
        c["cp"] = clopper_pearson(c["x"], c["n"]) if c["n"] else None
        return c

    cal_rows = []
    cal_md = {r["row"]: r for r in md_table(tables["calibration.md"])}
    for c in T.CANDIDATES + ["#2017/#2057"]:
        r = gt[c]
        cal_rows.append({"row": c, "clause": r["clause"], "P": r["P"], "title": r["title"], "url": r["url"],
                         "arm": arm(c, "CAL", r["P"], step="CAL"), "note": cal_md.get(c, {}).get("note", "")})

    s1_rows = []
    s1_md = {r["row"]: r for r in md_table(tables["s1.md"])}
    for row in (s1 or {}).get("rows", []):
        r = gt[row]
        s1_rows.append({"row": row, "clause": r["clause"], "P": r["P"], "F": r["F"], "title": r["title"], "url": r["url"],
                        "armP": arm(row, "P", r["P"], n=n1), "armF": arm(row, "F", r["F"], n=n1),
                        "md": s1_md.get(row, {})})
    rl = gt["#2017/#2057"]
    release_level = {"row": rl["row"], "clause": rl["clause"], "P": rl["P"], "F": rl["F"], "title": rl["title"],
                     "url": rl["url"], "armP": arm(rl["row"], "P", rl["P"], n=n1), "armF": arm(rl["row"], "F", rl["F"], n=n1)}

    rows_md = md_table(tables["rows.md"])
    for r in rows_md:
        g = gt.get(r["row"], {})
        r["title"], r["url"] = g.get("title", ""), g.get("url", "")

    ms_path = os.path.join(ROOT, "results", "tables", "mutation_score.json")
    ms = json.load(open(ms_path, encoding="utf-8")) if os.path.exists(ms_path) else None

    return {"tables": tables, "readme_block": readme_block, "gt": gt, "s1": s1, "n1": n1, "sel": sel,
            "cal": cal_rows, "s1_rows": s1_rows, "release_level": release_level, "rows": rows_md,
            "gate": gate_raw, "mutation": ms, "review": cal_review(),
            "s1_lines": md_lines(tables["s1.md"]), "cal_lines": md_lines(tables["calibration.md"]),
            "holm_bars": holm_bars(4, int(n1)),
            "power": {b: (min_q(int(n1), b, 0.8), min_q(int(n1), b, 0.95)) for b in sorted(set(holm_bars(4, int(n1))), reverse=True)}}


def trials_recorded(res) -> str:
    """'500 VALID TRIALS' as the README counts them, plus how many ran when a voided block ran more (#3140)."""
    arms = [c["arm"] for c in res["cal"]] + [a for r in res["s1_rows"] for a in (r["armP"], r["armF"])]
    arms += [res["release_level"]["armP"], res["release_level"]["armF"]]
    valid, used = sum(a["n"] for a in arms), sum(a["used"] for a in arms)
    return f"{valid} VALID TRIALS" + (f" · {used} RUN" if used != valid else "")


# --------------------------------------------------------------------------------------------------------------
# Sample histories, made by the repository's own builders; campaign histories when results/ holds them
# --------------------------------------------------------------------------------------------------------------
def load_params() -> dict:
    with open(os.path.join(ROOT, "prereg", "prereg.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def verdict_of(path: str, params: dict) -> list:
    h = H.fix_lineage(H.read_history(path))
    env = H.read_env(path) if os.path.exists(H.env_path(path)) else {}
    # the params the trial was checked with, as store.history.verify reads them
    return checker.check(h, env, env.get("params") or params)


def stress_history(params):
    """A long legal run of the reference model, for the viewer's performance (same model the mutation test uses)."""
    from reference_model import Sim
    s = Sim(7, params)
    A = s.create()
    s.advance(220)
    s.flush(A)
    B = s.fork(A)
    s.advance(220)
    P = s.capture(B)
    s.advance(120)
    C = s.start_from_point(P)
    s.advance(200)
    s.pause_resume(A)
    s.advance(160)
    s.hibernate_wake(C)
    s.advance(200)
    s.move(B, "move")
    s.advance(200)
    s.stop(C)
    s.advance(80)
    s.remove_all()
    return s.result()


def samples(out: str, params: dict) -> list[dict]:
    d = os.path.join(out, "data", "samples")
    os.makedirs(d, exist_ok=True)
    made = []

    def put(sid, recs_path, meta):
        # every history ships gzip (Pages does not compress .jsonl); the browser inflates it, the Python reader too
        ext = H.GZ
        dst = os.path.join(d, sid + ext)
        if recs_path.endswith(H.GZ):
            shutil.copyfile(recs_path, dst)
        else:
            with open(recs_path, "rb") as src, gzip.GzipFile(dst, "wb", mtime=0) as gz:
                shutil.copyfileobj(src, gz)
        env_src = H.env_path(recs_path)
        if os.path.exists(env_src):
            shutil.copyfile(env_src, os.path.join(d, sid + ".env.json"))
        v = verdict_of(dst, params)
        committed = H.verdict_path(recs_path)
        if os.path.exists(committed):
            want = json.load(open(committed, encoding="utf-8")).get("violations", [])
            key = lambda vs: sorted(json.dumps(x, sort_keys=True) for x in vs)  # noqa: E731
            if key(want) != key(v):
                raise SystemExit(f"{recs_path}: the checker no longer gives its recorded verdict {committed}")
            meta["committed_verdict"] = os.path.relpath(committed, ROOT).replace("\\", "/")
        n = sum(1 for _ in H.read_history(dst))
        meta.update({"id": sid, "file": f"data/samples/{sid}{ext}",
                     "env": f"data/samples/{sid}.env.json" if os.path.exists(env_src) else None,
                     "records": n, "bytes": os.path.getsize(dst), "violations": v})
        made.append(meta)

    # 1. campaign histories, when results/ holds any (the .jsonl files are large and usually live in run artifacts)
    for base, label in (("results/raw", "campaign"), ("results/quick/raw", "quick")):
        top = os.path.join(ROOT, base)
        paths = [p for p in (H.histories([top]) if os.path.isdir(top) else [])
                 if os.sep + "void" + os.sep not in p and os.sep + "replay" + os.sep not in p]
        for p in paths[:60]:
            rel = os.path.relpath(p, ROOT).replace("\\", "/")
            parts = rel[len(base) + 1:].split("/")
            seed = os.path.basename(H.stem(p))
            vpath = H.verdict_path(p)
            verdict = json.load(open(vpath, encoding="utf-8")) if os.path.exists(vpath) else None
            put(f"{label}-" + re.sub(r"[^A-Za-z0-9.]+", "-", "-".join(parts[:-1]) + "-" + seed),
                p, {"group": "Campaign trials" if label == "campaign" else "Quick-stage trials",
                    "kind": "campaign", "title": " ".join(parts[:-1]) + f" seed {seed}", "source": rel,
                    "description": f"Recorded by matrix/runner.py on a GitHub runner; kept under {base}/.",
                    "harness_error": (verdict or {}).get("harness_error")})

    # 1b. results/samples/: one real finalized trial and one history per liar mode (scripts/make-samples.py)
    idx = os.path.join(ROOT, "results", "samples", "index.json")
    for e in (json.load(open(idx, encoding="utf-8"))["samples"] if os.path.exists(idx) else []):
        hp = os.path.join(ROOT, "results", "samples", e["history"])
        rel = os.path.relpath(hp, ROOT).replace("\\", "/")
        if e["kind"] in ("campaign", "smoke"):
            env = json.load(open(H.env_path(hp), encoding="utf-8"))
            run = e.get("run") or next((int(m) for m in re.findall(r"-(5\d{10})-", " ".join(env.get("command", [])))), None)
            found = (f"the checker names {', '.join(e['clauses'])}" if e["clauses"] else "no violation")
            put("real-" + e["id"], hp, {
                "group": "Campaign trials" if e["kind"] == "campaign" else "Smoke trials (before calibration)",
                "kind": e["kind"], "source": rel, "run": run, "release": e["release"],
                "title": f"Real trial: row #{e['row']}, arm {e['arm']}, virtax {e['release']}, {found}",
                "description": f"Recorded by {e['source']}, "
                               f"seed {e['seed']}. virtax {env.get('install', {}).get('module_version', e['release'])} "
                               f"on kernel {env.get('host_kernel', '?')}, {env.get('wall_s', '?')} s wall. Finalized by "
                               "store/history.py (canary_g reports no clause reads are folded into canary_g_span "
                               "records), and rechecked here against its recorded verdict."})
        else:
            put(e["id"], hp, {
                "group": "Liar self-tests", "kind": "liar", "source": rel, "title": e["title"].capitalize(),
                "description": "The real probe binary run against a stand-in host service and the real recorder on "
                               "loopback (tests/test_liars_e2e.py). " + (
                                   "Honest: the checker must stay quiet." if not e["clauses"] else
                                   f"The probe is built to lie in one way; the checker must name {', '.join(e['clauses'])}.")
                               + " Not virtax: the ops and events are the test's own record of what it did."})

    # 2. the real probe check (a wiring check on a live virtax, no driver records)
    real_dir = os.path.join(SITE, "samples", "real")
    for mp in sorted(glob.glob(os.path.join(real_dir, "*.meta.json"))):
        meta = json.load(open(mp, encoding="utf-8"))
        put(os.path.basename(mp)[:-10], mp[:-10] + ".jsonl",
            {"group": "Real runner records", "kind": "real", **meta})

    tmp = tempfile.mkdtemp(prefix="backsight-samples-")
    try:
        _contract_samples(put, tmp)
    except Exception as e:  # noqa: BLE001 - a builder broken upstream drops its samples, it must not block the site
        print(f"WARNING: contract samples skipped: {type(e).__name__}: {e}")
    try:
        _model_samples(put, tmp, params, made)
    except Exception as e:  # noqa: BLE001
        print(f"WARNING: model samples skipped: {type(e).__name__}: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return made


def _contract_samples(put, tmp):
    # 3. contract builders: the real recorder, driver and merge against a stand-in cluster
    import test_contract_e2e as E
    sys.modules.setdefault("virtax", E.FAKE_SDK)
    for lost, sid, title, desc in (
            (False, "contract-clean", "Contract trial, clean",
             "The repository's real recorder, driver and merge code run a create, fork, stop and start against a "
             "stand-in cluster (tests/test_contract_e2e.py:build_trial). Every flushed write survives."),
            (True, "contract-lost-write", "Contract trial, one flushed write lost",
             "The same trial with one change: after the restart the guest reads its disk log back one record short "
             "of what fsync had confirmed (build_trial(lost_flushed_write=True)).")):
        sub = os.path.join(tmp, sid)
        E.build_trial(sub, lost)
        put(sid, H.history_path(sub, "e2e", "P", "0.1.27", 1),
            {"group": "Synthetic", "kind": "synthetic", "title": title, "description": desc,
             "source": "tests/test_contract_e2e.py"})


def _model_samples(put, tmp, params, made):
    # 4. the reference model, and two of the mutation test's own mutants applied to it
    from reference_model import full_history
    import mutants
    h, env = full_history(0, params)
    base = os.path.join(tmp, "model", "0.jsonl")
    H.write_history(base, h)
    H.write_env(base, env)
    put("model-full", base, {"group": "Synthetic", "kind": "synthetic", "title": "Reference model, every feature once",
                             "description": "tests/reference_model.py full_history(seed 0): a fork chain of depth 3, two "
                                            "machines from one point, move and back, pause, hibernate and wake, grow, stop, "
                                            "a vmm kill, netem and duplicated events. The mutation test starts from "
                                            "histories like this one.", "source": "tests/reference_model.py"})
    # M5, M8, M10, then one mutant for every clause no other sample fires, so each clause can be seen firing
    covered = {v["clause"] for x in made for v in x["violations"]}
    names = ["M5", "M8", "M10"]
    for n, (_, w) in mutants.KILLING.items():
        if w not in covered and n not in names and all(mutants.KILLING[k][1] != w for k in names):
            names.append(n)
    for name in names:
        fn, want = mutants.KILLING[name]
        m, seed = None, 0
        for seed in range(8):  # the first model history the mutant applies to
            m = fn(*((h, env) if seed == 0 else full_history(seed, params)), params, random.Random(1))
            if m is not None:
                break
        if m is None:
            continue
        mp = os.path.join(tmp, "model", f"{name}.jsonl")
        H.write_history(mp, m[0])
        H.write_env(mp, m[1])
        why = (fn.__doc__ or "").strip() or mutant_text().get(name, "")
        put(f"model-{name.lower()}", mp,
            {"group": "Synthetic", "kind": "synthetic", "title": f"Reference model + mutant {name} (must report {want})",
             "description": (f"The history above" if seed == 0 else f"tests/reference_model.py full_history(seed {seed})")
                            + f" with killing mutant {name} from tests/mutants.py applied: {why}",
             "source": "tests/mutants.py", "expect": want})

    sh_, se = stress_history(params)
    sp = os.path.join(tmp, "model", "long.jsonl")
    H.write_history(sp, sh_)
    H.write_env(sp, se)
    put("model-long", sp, {"group": "Synthetic", "kind": "synthetic", "title": "Reference model, long run",
                           "description": "A long legal run of tests/reference_model.py (three machines, a fork, a "
                                          "point, pause, hibernate, move, stop), built for the viewer's performance.",
                           "source": "site/build.py:stress_history"})


def mutant_text() -> dict:
    """method.md section 7's killing-mutant table: {M1: change}."""
    out = {}
    for line in md_section(read("docs/method.md"), "7. Mutation testing of the checker").split("\n"):
        m = re.match(r"\|\s*(M\d+)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def equivalent_text() -> dict:
    """Equivalent-mutant docstrings from tests/mutants.py, else method.md's parenthesised names."""
    import mutants
    out = {n: (fn.__doc__ or "").strip() for n, fn in mutants.EQUIVALENT.items()}
    body = md_section(read("docs/method.md"), "7. Mutation testing of the checker")
    for m in re.finditer(r"([^:,.(]+?) \(`(\w+)`\)", body):
        if not out.get(m.group(2)):
            out[m.group(2)] = m.group(1).strip().capitalize()
    return out


def mutant_docs() -> dict:
    import mutants
    table = mutant_text()
    return {n: ((fn.__doc__ or "").strip() or table.get(n, "")) for n, (fn, _) in mutants.KILLING.items()}


# --------------------------------------------------------------------------------------------------------------
# Python for the browser: the same files, copied byte for byte
# --------------------------------------------------------------------------------------------------------------
BROWSER_OK = {"checker", "store", "stats", "pytest", "yaml", "hypothesis", "reference_model", "mutants"}


def _imports(path: str) -> set:
    """Every module a file imports at module level, dotted, relative imports resolved against its package."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    pkg = os.path.relpath(os.path.dirname(path), ROOT).replace(os.sep, ".")
    mods = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                up = pkg.split(".")[: len(pkg.split(".")) - node.level + 1]
                base = ".".join(up + ([base] if base else []))
            mods.add(base)
            mods |= {f"{base}.{a.name}" for a in node.names}  # `from pkg import mod` imports pkg/mod.py
    return mods


def _local(mod: str):
    """The repo file a module name is, or None (stdlib or installed); sys.path in tests adds tests/ itself."""
    for base in (ROOT, os.path.join(ROOT, "tests")):
        stem = os.path.join(base, *mod.split("."))
        for f in (stem + ".py", os.path.join(stem, "__init__.py")):
            if os.path.isfile(f):
                return f
    return None


def browser_needs(test: str, bundled: set) -> set:
    """What a test reaches, through repo modules it imports, that the browser bundle lacks: a repo file not bundled,
    or a third-party module outside BROWSER_OK. An empty set means it runs in Pyodide."""
    stdlib, need, seen, todo = set(sys.stdlib_module_names), set(), set(), [test]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        for m in _imports(f):
            loc = _local(m)
            if loc is None:
                top = m.split(".")[0]
                if top not in stdlib and top not in BROWSER_OK and _local(top) is None:
                    need.add(top)
            elif os.path.abspath(loc) not in bundled:
                need.add(m)
            else:
                todo.append(loc)
    return need


def py_bundle(out: str) -> dict:
    files = []
    for pat in ("checker/*.py", "store/__init__.py", "store/history.py", "stats/*.py", "tests/*.py", "prereg/prereg.yaml", "prereg/exploratory.yaml",
                "results/tables/mutation_score.json"):
        files += sorted(glob.glob(os.path.join(ROOT, pat)))
    # test data only pytest reads (tests/test_history_store.py rechecks every committed sample, and
    # tests/test_real_false_alarms.py reads the real-history fixtures): fetched on first test run
    lazy = set(sorted(glob.glob(os.path.join(ROOT, "results", "samples", "*"))
                      + glob.glob(os.path.join(ROOT, "tests", "fixtures", "real", "*"))))
    files += sorted(lazy)
    manifest, tests = [], []
    for p in files:
        rel = os.path.relpath(p, ROOT).replace("\\", "/")
        dst = os.path.join(out, "py", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(p, dst)
        manifest.append({"path": rel, "sha256": hashlib.sha256(open(p, "rb").read()).hexdigest(), "bytes": os.path.getsize(p),
                         **({"lazy": True} if p in lazy else {})})
    for p in sorted(glob.glob(os.path.join(ROOT, "tests", "test_*.py"))):
        rel = os.path.relpath(p, ROOT).replace("\\", "/")
        need = browser_needs(p, {os.path.abspath(f) for f in files})
        # store.recorder is a TCP server; only store.history runs in the browser
        src = open(p, encoding="utf-8").read()
        if re.search(r"from store\.recorder|import store\.recorder|from store import recorder", src):
            need.add("store.recorder")
        tests.append({"path": rel, "browser": not need, "needs": sorted(need),
                      "slow": rel.endswith("test_mutation.py"), "long": rel.endswith("test_property.py")})
    reqs = [l.strip() for l in read("requirements.txt").split("\n") if l.strip() and not l.startswith("#")]
    pip = [r for r in reqs if r.split("==")[0].lower() == "hypothesis"]  # the one test dependency Pyodide does not ship
    return {"files": manifest, "tests": tests, "pyodide": PYODIDE, "pyodide_url": PYODIDE_URL, "pip": pip}


# --------------------------------------------------------------------------------------------------------------
# HTML
# --------------------------------------------------------------------------------------------------------------
NAV = (("index.html", "Overview"), ("results.html", "Results"), ("viewer.html", "History viewer"), ("run.html", "Run it yourself"))

MARK = ('<svg class="mark" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M2 6h7l3 6 3-6h7v12H2z" '
        'fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="miter"/><path d="M12 12v6" stroke="currentColor" '
        'stroke-width="1.5"/></svg>')


def page(name: str, title: str, desc: str, body: str, build: dict, scripts: tuple = (), head_extra: str = "") -> str:
    nav = "".join(f'<li><a href="{h}"{" aria-current=\"page\"" if h == name else ""}>{esc(t)}</a></li>' for h, t in NAV)
    js = "".join(f'<script type="module" src="{s}"></script>' for s in ("js/common.js",) + scripts)
    b = build
    run = (f' · built by run <a href="{run_url(b["run_id"])}"><code>{b["run_id"]}</code></a>' if b.get("run_id") else "")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#f6f6f3" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0f1114" media="(prefers-color-scheme: dark)">
<link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="preload" href="fonts/geist.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="fonts/geist-mono.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="css/site.css">
<script>try{{var t=localStorage.getItem('bs-theme');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t}}catch(e){{}}</script>
{head_extra}
</head>
<body data-page="{esc(name[:-5])}">
<a class="skip" href="#main">Skip to content</a>{'<a class="skip" href="#tl">Skip to the timeline</a>' if name == "viewer.html" else ""}
<header class="bar">
  <a class="brand" href="index.html">{MARK}<span>Backsight</span></a>
  <nav aria-label="Site"><ul>{nav}</ul></nav>
  <div class="bar-end">
    <a class="gh" href="{GH}">Repository<span class="ext" aria-hidden="true">↗</span></a>
    <button class="theme" type="button" data-theme-btn title="Colour theme: Auto follows your system"><span class="sr-only">Theme: </span><span data-theme-label>Auto</span></button>
  </div>
</header>
<main id="main" tabindex="-1">
{body}
</main>
<footer class="foot">
  <div class="foot-in">
    <p>Backsight: a self-tested history checker for <a href="https://github.com/boxd-sh/virtax">virtax</a>. Source, method and limits in the <a href="{GH}">repository</a>.</p>
  </div>
</footer>
{js}
</body>
</html>
"""


def fig(n: int, label: str, inner: str, cls: str = "", prov: str = "", fid: str = "") -> str:
    idattr = f' id="{fid}"' if fid else ""
    return (f'<figure class="fig {cls}"{idattr}><figcaption><span class="fig-n">FIG. {n}</span> {label}</figcaption>'
            f'{inner}{prov}</figure>')


# ---- small SVG charts ----
def waffle(cells: list, need: int, label: str) -> str:
    """One square per trial in seed order: hit, valid miss, not valid; empty squares are trials not run yet."""
    size, gap, per_row = 10, 2, 10 if need <= 10 else 25
    total = max(need, len(cells))
    rows = (total + per_row - 1) // per_row
    w, h = per_row * (size + gap) - gap, rows * (size + gap) - gap
    parts = []
    for i in range(total):
        x, y = (i % per_row) * (size + gap), (i // per_row) * (size + gap)
        if i < len(cells):
            c = cells[i]
            if not c["valid"]:
                parts.append(f'<g class="w-void"><rect x="{x+.5}" y="{y+.5}" width="{size-1}" height="{size-1}"/>'
                             f'<path d="M{x+2} {y+2}L{x+size-2} {y+size-2}"/><title>seed {c["seed"]}: not valid</title></g>')
            elif c["hit"]:
                parts.append(f'<rect class="w-hit" x="{x}" y="{y}" width="{size}" height="{size}"><title>seed {c["seed"]}: flagged</title></rect>')
            else:
                parts.append(f'<rect class="w-miss" x="{x+.5}" y="{y+.5}" width="{size-1}" height="{size-1}"><title>seed {c["seed"]}: not flagged</title></rect>')
        else:
            parts.append(f'<rect class="w-empty" x="{x+.5}" y="{y+.5}" width="{size-1}" height="{size-1}"/>')
    return f'<svg class="waffle" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(label)}">{"".join(parts)}</svg>'


def interval_strip(arms: list, label: str) -> str:
    """Per-trial rate with its Wilson 95% interval on a 0-1 axis; Clopper-Pearson upper bound as a tick."""
    w, rowh, pad = 240, 14, 6
    h = rowh * len(arms) + 16
    sx = lambda v: pad + v * (w - 2 * pad)  # noqa: E731
    g = [f'<line class="ax" x1="{sx(0)}" x2="{sx(1)}" y1="{h-14}" y2="{h-14}"/>']
    for t in (0, .25, .5, .75, 1):
        g.append(f'<line class="tick" x1="{sx(t)}" x2="{sx(t)}" y1="{h-14}" y2="{h-11}"/><text class="tl" x="{sx(t)}" y="{h-2}" text-anchor="middle">{t:g}</text>')
    for i, (name, a) in enumerate(arms):
        y = 4 + i * rowh + 4
        if not a["n"]:
            g.append(f'<text class="tl na" x="{sx(0)}" y="{y+3}">{esc(name)}: no valid trials yet</text>')
            continue
        lo, hi = a["wilson"]
        p = a["x"] / a["n"]
        g.append(f'<g class="iv iv-{name.lower()}"><line x1="{sx(lo):.1f}" x2="{sx(hi):.1f}" y1="{y}" y2="{y}"/>'
                 f'<circle cx="{sx(p):.1f}" cy="{y}" r="4"/><line class="cp" x1="{sx(a["cp"][1]):.1f}" x2="{sx(a["cp"][1]):.1f}" y1="{y-4}" y2="{y+4}"/>'
                 f'<title>{esc(name)}: {a["x"]}/{a["n"]} = {p:.3f}, Wilson 95% [{lo:.3f}, {hi:.3f}], Clopper-Pearson upper {a["cp"][1]:.3f}</title></g>')
    return f'<svg class="istrip" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(label)}">{"".join(g)}</svg>'


# ---- pages ----
def status_block(res, build, ms) -> str:
    """The three facts the first screen must answer: what it is, what it found, how to check."""
    g = res["gate"]
    usable = len(g["usable"]) if g else 0
    total = len(g["releases"]) if g else 0
    trials = trials_recorded(res)
    if trials == 0:
        found = ('<p class="verdict-line"><span class="chip chip-none">NO CAMPAIGN RESULT YET</span></p>'
                 '<p>No calibration, Stage 1 or release-level trial is recorded under <code>results/raw/</code>, so the site makes '
                 'no detection claim. Each result will appear on the <a href="results.html">Results</a> page, computed from that '
                 'folder, when the campaign records it.</p>')
    else:
        k = [l for l in res["s1_lines"] if l.startswith("Headline:")]
        found = (f'<p class="verdict-line"><span class="chip chip-live">{trials}</span></p>'
                 f'<p>{md_inline(k[0]) if k else "Stage 1 not finished; see Results."}</p>')
    mt = ""
    if ms:
        k, e = ms["killing"], ms["equivalent"]
        mt = (f'<li><span class="k">Checker self-test</span> <b>{k["caught_right_clause"]}/{k["applied"]}</b> mutated histories '
              f'flagged under the right clause, <b>{e["flagged"]}/{e["applied"]}</b> legal variants flagged. Model histories, '
              f'not virtax recordings.</li>')
    return f"""
<div class="facts">
  <section class="fact" aria-labelledby="f-found"><h2 id="f-found" class="lab">What it found</h2>{found}
    <ul class="kv">
      <li><span class="k">Release gate</span> <b>{usable}/{total}</b> virtax releases install and pass the lifecycle smoke on one runner.</li>
      {mt}
    </ul>
  </section>
  <section class="fact" aria-labelledby="f-check"><h2 id="f-check" class="lab">Check it yourself</h2>
    <ol class="steps">
      <li><a class="act" href="viewer.html">[ Open a history ]</a> Real and sample histories as swimlanes, violations on the records they cite.</li>
      <li><a class="act" href="run.html">[ Run the checker here ]</a> The repository's Python checker and its tests, in your browser. No install.</li>
      <li><a class="act" href="run.html#kvm">[ Run a real trial ]</a> Fork, enable Actions, run <code>campaign.yml</code> (stage quick). No secrets.</li>
    </ol>
  </section>
</div>"""


def cal_review() -> dict:
    """The sentences of prereg/CHANGELOG.md's calibration-review entry that carry the two incomplete fixes' numbers,
    quoted as written (the site types none of them), and the entry's line for the link."""
    md = read("prereg/CHANGELOG.md")
    lines = md.split("\n")
    at = next((i for i, l in enumerate(lines) if l.startswith("## ") and "calibration review" in l), None)
    if at is None:
        raise SystemExit("prereg/CHANGELOG.md: no calibration-review entry")
    end = next((i for i in range(at + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    text = " ".join(l.strip() for l in lines[at + 1:end] if l.strip())
    sents = re.split(r"(?<=[.)])\s+(?=[A-Z(])", text)
    sents = [x for x in sents if "privately" not in x]  # the disclosure is private; the site does not quote it

    def pick(*keys):
        out = [next((x for x in sents if k in x), None) for k in keys]
        if None in out:
            raise SystemExit(f"prereg/CHANGELOG.md calibration review: no sentence with {keys[out.index(None)]!r}")
        return out
    return {"line": at + 1, "heading": lines[at][3:],
            # not the first account of the draws, which the same entry corrects after S1: what fired, and the S1 counts
            "I5": pick("which is #2980's fixed release", "copies sharing draws"),
            "I1b": pick("one constant offset", "started from a point")}


def found_html(res, samples_meta=()) -> str:
    """The home page's first screen: the README's Stage 1 table (report/tables.py headline()), each arm's progress."""
    md = res["tables"]["headline.md"]
    rows = {re.match(r"\[([^\]]+)\]", r["virtax bug"]).group(1): r for r in md_table(md)}
    prose = [l for l in md_lines(md)]
    n1 = int(res["n1"])

    def arm_cell(flag, a, name, rel):
        left = (f'<span class="prog">{a["n"]} of {a["need"]} trials in</span>' if not a["complete"] else "")
        lab = f'{name} arm, virtax {rel}: {a["n"]} of {a["need"]} valid trials, {a["x"]} flagged'
        return f'<td class="num"><b>{esc(flag)}</b>{left}{waffle(a["cells"], n1, lab)}</td>'
    def trial_link(r):  # a committed P-arm history where the row's own clause fired, opened at that violation
        smp = next((x for x in samples_meta if x["id"].startswith(f'real-{r["row"].lstrip("#")}-P-')
                    and any(v["clause"] == r["clause"] for v in x["violations"])), None)
        if not smp:
            return ""
        k = next(i for i, v in enumerate(smp["violations"]) if v["clause"] == r["clause"])
        return (f'<a class="sub" href="viewer.html#s={urllib.parse.quote(smp["id"])}&amp;x={k}">open a flagged trial</a>')
    body = []
    for r in res["s1_rows"]:
        m = rows[r["row"]]
        v = m["verdict"]
        chip = ("chip-o" if v == "running" else "chip-live" if "detected" in v and "not" not in v else "chip-none")
        body.append(f'<tr><th scope="row"><a href="{esc(r["url"])}">{esc(r["row"])}</a><span class="sub">{esc(r["title"])}</span></th>'
                    f'<td><code>{esc(r["clause"])}</code><span class="sub">{esc(r["P"])} vs {esc(r["F"])}</span></td>'
                    + arm_cell(m["flagged on P"], r["armP"], "P", r["P"]) + arm_cell(m["flagged on F"], r["armF"], "F", r["F"])
                    + f'<td class="num">{esc(m["Holm p"])}</td><td><span class="chip {chip}">{md_inline(v)}</span>{trial_link(r)}</td></tr>')
    table = ('<div class="tscroll"><table class="rt rt-found"><thead><tr><th scope="col">virtax bug</th><th scope="col">Clause, P vs F</th>'
             '<th scope="col">Flagged on P</th><th scope="col">Flagged on F</th><th scope="col">Holm p</th><th scope="col">Verdict</th>'
             f'</tr></thead><tbody>{"".join(body)}</tbody></table></div>') if body else ""
    intro, rest = (prose[0], prose[1:]) if body else ("", prose)
    base = os.path.join(ROOT, "results", "tables", "baseline.md")
    if os.path.exists(base):  # written by report/baseline.py from the histories (recheck.yml), so not by T.build
        summary = md_lines(open(base, encoding="utf-8").read())[-1]
        rest = rest + [f"Against the API's own word: {summary[0].lower() + summary[1:]} [Baseline table]({blob('results/tables/baseline.md')})."]
    cores = []
    for f in sorted(glob.glob(os.path.join(ROOT, "results", "shrink", "*", "report.json"))):
        d = json.load(open(f, encoding="utf-8"))
        if d.get("status") == "shrunk":
            a, b = d["original"]["len"], d["core"]["len"]
            cores.append(f'#{d["row"]} ({d["clause"]}) ' + (f"{a} ops, already minimal" if a == b else f"{a} ops to {b}")
                         + f', fired in {d["score"]["k"]} of {d["score"]["n"]} fresh trials')
    if cores:
        rest = rest + ["Shrunk on real virtax, replaying each candidate schedule: " + "; ".join(cores)
                       + f". [Cores]({blob('results/shrink')})."]
    seq = os.path.join(ROOT, "results", "tables", "sequential.md")
    if os.path.exists(seq):  # written and checked by report.sh
        rest = rest + [f"Read as a group-sequential test (retrospective): {md_lines(open(seq, encoding='utf-8').read())[-1].split(': ', 1)[-1]} "
                       f"[Looks]({blob('results/tables/sequential.md')})."]
    xp = os.path.join(ROOT, "results", "tables", "exploratory.md")
    if os.path.exists(xp):  # written and checked by report.sh; only rows with both releases run
        for l in open(xp, encoding="utf-8").read().splitlines():
            c = [x.strip() for x in l.strip("|").split("|")]
            if l.startswith("| #") and len(c) == 6 and c[4] not in ("-", ""):
                rest = rest + [f"Exploratory, after Stage 1: clause {c[1]} flags virtax {c[0]} in {c[2].split(': ')[1]} trials on "
                               f"{c[2].split(':')[0]} and {c[3].split(': ')[1]} on {c[3].split(':')[0]}, its fixed release "
                               f"(one-sided p {c[4]}). [Exploratory rows]({blob('results/tables/exploratory.md')})."]
    return (f'<p class="lede">{md_inline(intro, "results/tables/")}</p>{table}'
            + "".join(f'<p class="found-cal">{md_inline(l, "results/tables/")}</p>' for l in rest)
            + '<p class="found-more"><a href="results.html">Every table, interval and trial →</a></p>')


def fixes_html(res, samples_meta) -> str:
    """Two fixes calibration found incomplete, in the changelog's own sentences, each opening a real history."""
    cr = res["review"]
    gt = res["gt"]
    fixed = next((r for r in gt.values() if r["clause"] == "I5" and r["F"] == "0.1.27"), None)
    real = sorted((s for s in samples_meta if s["kind"] == "campaign" and s.get("release") == "0.1.27"), key=lambda s: s["bytes"])
    used, cards = set(), []
    for cid, head in (("I5", "Copies started from one point share their first random draws"),
                      ("I1b", "A restored guest's wall clock stays behind")):
        have = [s for s in real if any(v["clause"] == cid for v in s["violations"])]
        smp = next((s for s in have if s["id"] not in used), have[0] if have else None)
        link = ""
        if smp:
            used.add(smp["id"])
            k = next(i for i, v in enumerate(smp["violations"]) if v["clause"] == cid)
            n = sum(v["clause"] == cid for v in smp["violations"])
            link = (f'<p><a class="act" href="viewer.html#s={urllib.parse.quote(smp["id"])}&amp;x={k}">[ open the {cid} records ]</a> '
                    f'<span class="dim">{esc(smp["title"])}: {n} {cid} violations in {smp["records"]} records.</span></p>')
        sub = (f'<a href="{esc(fixed["url"])}">{esc(fixed["row"])}</a>\'s fix, virtax {esc(fixed["F"])}' if cid == "I5" and fixed
               else "after a start from a point, virtax 0.1.27")
        cards.append(f'<div class="fix"><h3><span class="chip chip-crit">{cid}</span> {esc(head)}</h3><p class="sub">{sub}</p>'
                     + "".join(f"<p>{md_inline(x, '')}</p>" for x in cr[cid]) + link + "</div>")
    return (f'<section class="sec fixes" aria-labelledby="h-fixes"><div class="sec-head"><h2 id="h-fixes">Two promises still broken on 0.1.27</h2>'
            f'<p>Found by calibration before any Stage 1 trial; Stage 1 saw both again on 0.1.27. The blind walk on 0.1.29 saw the '
            f'shared draws again but not the slow clock. Quoted from <a href="{blob("prereg/CHANGELOG.md", cr["line"])}">'
            f'prereg/CHANGELOG.md</a> ({md_inline(cr["heading"], "")}).</p></div>'
            f'<div class="fix-grid">{"".join(cards)}</div></section>')


def overview(res, build, docs, why, ms, samples_meta) -> str:
    lim = md_bullets(md_section(read("docs/limits.md"), "1. Results"))
    lim += md_bullets(md_section(read("docs/limits.md"), "2. Checker"))[:3]
    def lead(b):  # the bold lead and the sentence after it
        m = re.match(r"(\*\*[^*]+\*\*)\s*(.*?(?:\.|$))(?:\s|$)", b)
        return f"{md_inline(m.group(1))} {md_inline(m.group(2))}" if m else md_inline(b.split(". ")[0] + ".")
    lim_html = "".join(f"<li>{lead(b)}</li>" for b in lim)
    groups = {}
    for cid, c in docs.items():
        groups.setdefault(c["group"], []).append(c)
    # for every clause, the history that shows it firing: a real-probe liar run first, then a model mutant
    rank = {"liar": 0, "synthetic": 1}
    fire = {}
    for smp in sorted(samples_meta, key=lambda x: rank.get(x["kind"], 2)):
        for k, v in enumerate(smp["violations"]):
            fire.setdefault(v["clause"], (smp, k))

    def fire_link(cid):
        if cid not in fire:
            return '<span class="fire none">no sample history fires it</span>'
        smp, k = fire[cid]
        return (f'<a class="fire" href="viewer.html#s={urllib.parse.quote(smp["id"])}&amp;x={k}" '
                f'title="{esc(smp["title"])}">[ see it fire ]</a>')
    inv = []
    for gname, cl in groups.items():
        items = "".join(
            f'<li><a class="cid" href="viewer.html#clause={urllib.parse.quote(c["id"])}" title="{esc(c["id"])}">{esc(c["id"])}</a>'
            f'<span>{md_inline(why.get(c["id"], "")) or esc(c["text"].split(chr(10))[0][len(c["id"]):].strip())} {fire_link(c["id"])}</span></li>' for c in cl)
        mod = cl[0]["module"]
        inv.append(f'<div class="inv"><h3><span class="lab">{esc(gname.split(" ")[0])}</span> {esc(" ".join(gname.split(" ")[1:]).capitalize())}</h3>'
                   f'<ul>{items}</ul><p class="src"><a href="{blob(mod)}"><code>{esc(mod)}</code></a></p></div>')
    # a real runner history the checker flags, else the synthetic contract sample
    hero_sample = min((s for s in samples_meta if s["kind"] in ("campaign", "smoke") and s["violations"]), key=lambda s: s["bytes"], default=None) or (
                       next((s for s in samples_meta if s["id"] == "contract-lost-write"), None))
    hero_src = ("real virtax on a GitHub runner" + (f", run {hero_sample['run']}" if hero_sample.get("run") else "")
                if hero_sample and hero_sample["kind"] in ("campaign", "smoke") else "synthetic")
    hero_v = hero_sample["violations"][0] if hero_sample and hero_sample["violations"] else None
    bars = res["holm_bars"]
    q80 = res["power"][bars[0]][0]
    hero_fig = fig(1, f'A recorded history, checked. <span class="dim">Sample: {esc(hero_sample["title"]) if hero_sample else ""} ({esc(hero_src)}).</span>',
                   f'<div class="hero-view" data-hero data-sample="{esc(hero_sample["id"]) if hero_sample else ""}">'
                   f'<canvas aria-hidden="true"></canvas>'
                   f'<div class="hero-call" hidden><span class="chip chip-crit">× {esc(hero_v["clause"]) if hero_v else ""}</span> '
                   f'<span class="hero-detail">{esc(hero_v["detail"]) if hero_v else ""}</span>'
                   f'<span class="hero-why">{md_inline(why.get(hero_v["clause"], "")) if hero_v else ""}</span></div>'
                   f'<p class="sr-only">{esc(hero_sample["title"]) if hero_sample else ""}: the checker reports '
                   f'{esc(", ".join(v["clause"] + ": " + v["detail"] for v in hero_sample["violations"])) if hero_sample else ""}</p>'
                   f'</div><p class="fig-foot"><a href="viewer.html#s={esc(hero_sample["id"]) if hero_sample else ""}&amp;x=0">Open this history in the viewer →</a></p>',
                   cls="fig-hero")
    return f"""
<section class="found" aria-labelledby="h1">
  <p class="lab eyebrow">A history checker for virtax</p>
  <h1 id="h1">What Backsight found</h1>
  {found_html(res, samples_meta)}
</section>
{fixes_html(res, samples_meta)}
<section class="hero sec" aria-labelledby="h-what">
  <div class="hero-text">
    <h2 id="h-what" class="h-big">Backsight checks what a virtax machine actually saw.</h2>
    <p class="lede">A probe inside the guest records its clocks, memory, disk and heartbeats while the cluster captures, forks, hibernates and wakes it under faults (moves need a second worker and have not run). One recorder puts the driver's operations, virtax's events and the guest's records on one clock. A pure Python checker then tests that history against {len(docs) - len(checker.EMPTY)} clauses of six invariants a virtax user relies on ({", ".join(checker.EMPTY)} has no predicate of its own yet).</p>
  </div>
  {status_block(res, build, ms)}
</section>
{hero_fig}
<section class="sec" aria-labelledby="h-checks">
  <div class="sec-head"><h2 id="h-checks">What it checks</h2>
  <p>Each clause is a predicate over one history. A violation names the clause and the records that break it. The sentence beside each clause is from <a href="{blob('docs/method.md')}">docs/method.md</a>; the formal statement, from the checker's own docstring, opens with the clause.</p></div>
  <div class="invs">{''.join(inv)}</div>
</section>
<section class="sec" aria-labelledby="h-pipe">
  <div class="sec-head"><h2 id="h-pipe">How a history is made</h2>
  <p>Six sources, one clock. The recorder stamps every record on arrival (<code>rt</code>), so ordering never mixes guest time with host time. The file format is <a href="{blob('docs/history-schema.md')}">docs/history-schema.md</a>.</p></div>
  {fig(2, 'Pipeline, with the code for each stage.', pipeline_html(), cls='fig-pipe')}
</section>
<section class="sec" aria-labelledby="h-claim">
  <div class="sec-head"><h2 id="h-claim">The claim, and how it can fail</h2></div>
  <div class="claim">
    <p>Firing on virtax proves nothing: a checker that always fires would do that. So each ground-truth row pairs a release <b>P</b> that still has a known, since-fixed bug with the release <b>F</b> that fixed it, runs the same seeded schedules on both, and asks whether the row's own clause is flagged significantly more often on P. One-sided Fisher exact per row, Holm over the preregistered rows, α = 0.05. Rows, thresholds, seeds and the selection rule were fixed in the repository in <a href="{GH}/tree/{BRANCH}/prereg"><code>prereg/</code></a> before any trial.</p>
    <p>At n = {res['n1']} trials per arm and no F-arm hits, a row must reach <b>{' / '.join(map(str, bars))}</b> of {res['n1']} flagged P trials at Holm steps 1 to {len(bars)}. A bug that triggers in fewer than about {q80:.0%} of trials will often be inconclusive, and the tables will say "inconclusive", not "absent". <span class="dim">(Computed by <code>stats/power.py</code> at build.)</span></p>
  </div>
</section>
<section class="sec" aria-labelledby="h-lim">
  <div class="sec-head"><h2 id="h-lim">Known limits</h2><p>Every known weakness is listed in <a href="{blob('docs/limits.md')}">docs/limits.md</a>. The first ones:</p></div>
  <ul class="limits">{lim_html}</ul>
</section>
"""


def pipeline_html() -> str:
    src = [("driver", "driver/", "seeded op schedule: t_req, t_ack, status"),
           ("event", "store/recorder.py", "virtax Cluster events, Machine.Moving"),
           ("nemesis", "nemesis/", "kill, restart, netem, pool_fill"),
           ("probe", "probe/ → hostsvc/", "guest clocks, canaries, disk log, heartbeats, entropy; tagged by WhoIs")]
    s = "".join(f'<li class="src-{k}"><span class="sw" aria-hidden="true"></span><b>{k}</b><code>{esc(p)}</code><span>{esc(d)}</span></li>' for k, p, d in src)
    stages = [("Recorder", "store/recorder.py", "one clock: rt"), ("History", "results/raw/…/seed.jsonl", "+ env.json"),
              ("Checker", "checker/", "pure: I1 to I6"), ("Stats", "stats/", "Fisher exact, Holm"), ("Tables", "results/tables/", "this site")]
    st = "".join(f'<li><b>{esc(a)}</b><code>{esc(b)}</code><span>{esc(c)}</span></li>' for a, b, c in stages)
    return f'<div class="pipe"><ul class="pipe-src">{s}</ul><ol class="pipe-st">{st}</ol></div>'


AFTER_S1 = (("heldout", "Held-out fixed releases", "heldout.md"),
            ("blocks", "Blocks as the unit", "blocks.md"),
            ("baseline", "Against the API's own word", "baseline.md"),
            ("exploratory", "Exploratory rows, after Stage 1", "exploratory.md"))


def after_s1() -> str:
    """The tables made after Stage 1 (never counted in it), rendered from their committed files as they are."""
    out = []
    for sid, title, f in AFTER_S1:
        path = f"results/tables/{f}"
        if not os.path.exists(os.path.join(ROOT, path)):
            continue
        out.append(f'<section class="sec" id="{sid}" aria-labelledby="h-{sid}"><div class="sec-head"><h2 id="h-{sid}">{esc(title)}</h2>'
                   f'<p>From <a href="{blob(path)}"><code>{path}</code></a>, as committed.</p></div>{md_block(read(path), "results/tables/")}</section>')
    return "".join(out)


def results_page(res, build, prov) -> str:
    g = res["gate"]
    trials = trials_recorded(res)
    # ---- headline
    if trials == 0:
        head = ('<p class="verdict-line"><span class="chip chip-none">NO CAMPAIGN RESULT YET</span></p>'
                '<p class="lede">No calibration, Stage 1 or release-level trial is recorded under <code>results/raw/</code>. Every table below '
                'is computed from that folder at build time by <code>report/tables.py</code>\'s own functions, so each one says '
                'what is pending instead of showing a number. The gate and the checker self-test are real and shown in full.</p>')
    else:
        hl = [l for l in res["s1_lines"] if l.startswith("Headline:")]
        head = f'<p class="verdict-line"><span class="chip chip-live">{trials}</span></p><p class="lede">{md_inline(hl[0]) if hl else "Stage 1 has not finished; partial counts below."}</p>'

    # ---- S1
    n1 = res["n1"]
    if res["s1"] is None:
        s1 = (f'<div class="pending"><p><b>Stage 1 has not started.</b> {md_inline(res["s1_lines"][0])}</p>'
              f'<p>Stage 1 tests the (at most) 4 calibration-selected rows, P vs F, {n1} valid trials per arm. When <code>prereg/s1.yaml</code> '
              f'is in the repository, each row appears here with its P and F trials as squares (one per seed, in seeds.txt order), the '
              f'Fisher p, the Holm-adjusted p, and the Wilson 95% interval of each arm\'s rate.</p></div>')
    else:
        rows = []
        for r in res["s1_rows"]:
            md = r["md"]
            rows.append(f'<tr><th scope="row"><a href="{esc(r["url"])}">{esc(r["row"])}</a><span class="sub">{esc(r["title"])}</span></th>'
                        f'<td><code>{esc(r["clause"])}</code></td>'
                        f'<td class="num">{r["armP"]["x"]}/{r["armP"]["n"]}<br>{waffle(r["armP"]["cells"], n1, "P arm trials")}</td>'
                        f'<td class="num">{r["armF"]["x"]}/{r["armF"]["n"]}<br>{waffle(r["armF"]["cells"], n1, "F arm trials")}</td>'
                        f'<td class="num">{esc(md.get("p", "-"))}</td><td class="num">{esc(md.get("Holm p", "-"))}</td>'
                        f'<td>{interval_strip([("P", r["armP"]), ("F", r["armF"])], "rates with intervals")}</td>'
                        f'<td>{esc(md.get("result", ""))}</td></tr>')
        s1 = ('<div class="tscroll"><table class="rt"><thead><tr><th scope="col">Row</th><th scope="col">Clause</th><th scope="col">P hits/n</th>'
              '<th scope="col">F hits/n</th><th scope="col">Fisher p</th><th scope="col">Holm p</th><th scope="col">Rate, Wilson 95%</th>'
              f'<th scope="col">Result</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
              + "".join(f"<p>{md_inline(l)}</p>" for l in res["s1_lines"]))
    rl = res["release_level"]
    rl_line = [l for l in res["s1_lines"] if l.startswith(rl["row"])]
    rl_html = (f'<div class="rl"><div><h3><a href="{esc(rl["url"])}">{esc(rl["row"])}</a> <code>{esc(rl["clause"])}</code> '
               f'<span class="dim">{esc(rl["P"])} vs {esc(rl["F"])}</span></h3><p class="sub">{esc(rl["title"])}</p>'
               f'<p>{md_inline(rl_line[0]) if rl_line else ""}</p><p class="dim">Release-level: reported in its own column and never counted in k, because more than one fix between P and F matches its clause.</p></div>'
               f'<div class="arms"><div><span class="lab">P {esc(rl["P"])} · {rl["armP"]["x"]}/{rl["armP"]["n"]}</span>{waffle(rl["armP"]["cells"], n1, "P arm trials")}</div>'
               f'<div><span class="lab">F {esc(rl["F"])} · {rl["armF"]["x"]}/{rl["armF"]["n"]}</span>{waffle(rl["armF"]["cells"], n1, "F arm trials")}</div>'
               f'{interval_strip([("P", rl["armP"]), ("F", rl["armF"])], "release-level rates with intervals")}</div></div>')

    # ---- calibration
    need = int(res["sel"].get("calibration", {}).get("trials_per_row", 10))
    crow = "".join(
        f'<tr><th scope="row"><a href="{esc(c["url"])}">{esc(c["row"])}</a><span class="sub">{esc(c["title"])}</span></th>'
        f'<td><code>{esc(c["clause"])}</code></td><td class="num">{esc(c["P"])}</td>'
        f'<td class="num">{c["arm"]["x"]}/{c["arm"]["n"]}</td><td>{waffle(c["arm"]["cells"], need, c["row"] + " calibration trials")}</td>'
        f'<td>{interval_strip([("CAL", c["arm"])], c["row"] + " calibration rate")}</td><td>{esc(c["note"])}</td></tr>'
        for c in res["cal"])
    if not any(c["arm"]["used"] for c in res["cal"]):
        notes = {c["note"] for c in res["cal"]}
        one = len(notes) == 1  # the same note on every row is said once, in the caption
        crow = "".join(f'<tr><th scope="row"><a href="{esc(c["url"])}">{esc(c["row"])}</a><span class="sub one" title="{esc(c["title"])}">{esc(c["title"])}</span></th>'
                       f'<td><code>{esc(c["clause"])}</code></td><td class="num">{esc(c["P"])}</td>'
                       + ("" if one else f'<td class="num">0/0</td><td>{esc(c["note"])}</td>') + '</tr>' for c in res["cal"])
        cap = (f'<caption>All {len(res["cal"])} rows: 0/0 valid trials, {esc(next(iter(notes)))}.</caption>' if one else "")
        cal = (f'<p class="pending">No calibration trial has run. When one does, each row shows its {need} trials as squares and its rate with a Wilson 95% interval.</p>'
               f'<div class="tscroll"><table class="rt rt-cal">{cap}<thead><tr><th scope="col">Row</th><th scope="col">Clause</th><th scope="col">P</th>'
               + ("" if one else '<th scope="col">Hits/valid</th><th scope="col">Note</th>') + '</tr></thead>'
               f'<tbody>{crow}</tbody></table></div>' + "".join(f"<p>{md_inline(l)}</p>" for l in res["cal_lines"] if not l.startswith("#")))
    else:
        cal = (f'<div class="tscroll"><table class="rt"><thead><tr><th scope="col">Row</th><th scope="col">Clause</th><th scope="col">P</th>'
               f'<th scope="col">Hits/valid</th><th scope="col">Trials ({need} per row)</th><th scope="col">Rate, Wilson 95%</th><th scope="col">Note</th></tr></thead>'
               f'<tbody>{crow}</tbody></table></div>' + "".join(f"<p>{md_inline(l)}</p>" for l in res["cal_lines"] if not l.startswith("#")))
    cal_legend = "" if not any(c["arm"]["used"] for c in res["cal"]) else legend_html()

    # ---- rows
    rrow = "".join(f'<tr data-where="{esc(r["where"])}"><th scope="row"><a href="{esc(r["url"])}">{esc(r["row"])}</a><span class="sub">{esc(r["title"])}</span></th>'
                   f'<td><code>{esc(r["clause"])}</code></td><td class="num">{esc(r["P"])}</td><td class="num">{esc(r["F"])}</td>'
                   f'<td>{esc(r["where"].replace("_", " "))}</td><td>{esc(r["status"])}</td></tr>' for r in res["rows"])
    where = {}
    for r in res["rows"]:
        where[r["where"]] = where.get(r["where"], 0) + 1
    rows_html = (f'<p>{len(res["rows"])} rows: ' + ", ".join(f"{n} {w.replace('_', ' ')}" for w, n in where.items()) +
                 '. Rows marked <i>rig</i> need two workers; a GitHub runner is one server and cannot move a machine.</p>'
                 f'<div class="tscroll"><table class="rt rt-rows"><thead><tr><th scope="col">Row</th><th scope="col">Clause</th><th scope="col">P</th><th scope="col">F</th>'
                 f'<th scope="col">Where</th><th scope="col">Status</th></tr></thead><tbody>{rrow}</tbody></table></div>')

    # ---- gate
    gate_html = gate_matrix(g) if g else '<p class="pending">results/gate/gate.json is not in the repository yet.</p>'
    why13 = [b for b in md_bullets(md_section(read("docs/limits.md"), "5. virtax and the single-node setup")) if "0.1.11" in b]
    gate_note = f'<p class="gate-why">{md_inline(why13[0])}</p>' if why13 else ""

    sidx = os.path.join(ROOT, "results", "samples", "index.json")
    real = [x for x in json.load(open(sidx, encoding="utf-8"))["samples"] if x["kind"] in ("campaign", "smoke")] if os.path.exists(sidx) else []
    # the stage releases scripts/publish-histories.sh makes; git tags say which exist, the API only adds sizes
    tags = set(sh("git", "tag", "-l", "campaign-*").split())
    api = {r["tag"]: r for r in (prov.get("releases") or [])}
    rrows = ""
    for st, what in (("cal", "calibration"), ("s1", "Stage 1"), ("quick", "quick stage")):
        tag = f"campaign-{st}"
        if tag in tags or tag in api:
            r = api.get(tag)
            extra = f' · {r["assets"]} files, {r["bytes"] / 2**20:,.0f} MB · {esc(r["date"])}' if r else ""
            state = f'<a href="{GH}/releases/tag/{tag}">published</a>{extra}'
        else:
            state = "not published: the stage has not finished"
        rrows += f'<tr><th scope="row">{what}</th><td><code>{tag}</code></td><td>{state}</td></tr>'
    hist_html = (f'<div class="tscroll"><table class="rt rt-small"><thead><tr><th scope="col">Stage</th><th scope="col">Release</th>'
                 f'<th scope="col">Full histories</th></tr></thead><tbody>{rrows}</tbody></table></div>'
                 '<p>To recheck a published stage: <code>gh release download campaign-s1 -p \'2051-P.tar\'</code>, '
                 '<code>tar -xf 2051-P.tar -C results/raw</code>, then <code>python3 -m store.history verify results/raw/2051/P</code>: '
                 'every history must give its recorded verdict again.</p>')
    if real:
        items = "".join(
            f'<li><a href="viewer.html#s=real-{esc(r["id"])}">row #{esc(r["row"])} arm {esc(r["arm"])} on virtax {esc(r["release"])}</a>: '
            f'{r["records"]:,} records, {esc(", ".join(r["clauses"]) + " fires" if r["clauses"] else "no violation")}'
            + (f' (smoke run <a href="{GH}/actions/runs/{r["run"]}">{r["run"]}</a>)' if r.get("run") else "") + '</li>'
            for r in real)
        hist_html += (f'<p>Already in the repository, under <a href="{GH}/tree/{BRANCH}/results/samples"><code>results/samples/</code></a>: '
                      f'{len(real)} real finalized trial{"s" if len(real) != 1 else ""} from smoke runs before calibration, and one history per liar mode of the real probe.</p>'
                      f'<ul>{items}</ul>')
    ms_ = res["mutation"]
    s1_state = ("not started" if res["s1"] is None else next((l[len("Headline: "):] for l in res["s1_lines"] if l.startswith("Headline:")), "in progress"))
    cells = [("Stage 1", s1_state, "#s1"),
             ("Release gate", f'{len(g["usable"])}/{len(g["releases"])} usable' if g else "not run", "#gate")]
    if ms_:
        cells.append(("Checker self-test", f'{ms_["killing"]["caught_right_clause"]}/{ms_["killing"]["applied"]} caught · {ms_["equivalent"]["flagged"]}/{ms_["equivalent"]["applied"]} false alarms', "#mut"))
    summary = '<ul class="sumstrip">' + "".join(f'<li><a href="{h}"><span class="lab">{esc(k)}</span><b>{esc(v)}</b></a></li>' for k, v, h in cells) + "</ul>"
    mut = mutation_html(res["mutation"]) if res["mutation"] else '<p class="pending">results/tables/mutation_score.json is not in the repository yet.</p>'
    bars = res["holm_bars"]
    pw = "".join(f'<tr><td class="num">{b}</td><td class="num">{q[0]:.3f}</td><td class="num">{q[1]:.3f}</td></tr>' for b, q in res["power"].items())
    return f"""
<section class="page-head" aria-labelledby="h1"><p class="lab eyebrow">Results</p><h1 id="h1">What the campaign has shown so far</h1>{head}
{summary}
<nav class="toc" aria-label="On this page"><ol><li><a href="#s1">Stage 1</a></li><li><a href="#heldout">Held-out</a></li><li><a href="#blocks">Blocks</a></li><li><a href="#baseline">API baseline</a></li><li><a href="#exploratory">Exploratory</a></li><li><a href="#rl">Release-level row</a></li><li><a href="#cal">Calibration</a></li><li><a href="#rows">All rows</a></li><li><a href="#gate">Release gate</a></li><li><a href="#mut">Mutation score</a></li><li><a href="#hist">Full histories</a></li><li><a href="#design">Design numbers</a></li></ol></nav></section>
<section class="sec" id="s1" aria-labelledby="h-s1"><div class="sec-head"><h2 id="h-s1">Stage 1: P vs F</h2><p>One-sided Fisher exact per row on x<sub>P</sub>/{n1} against x<sub>F</sub>/{n1}, Holm over exactly the preregistered rows.</p></div>
{fig(1, 'Stage 1 rows.', s1, prov=prov_html(prov.get('prereg/s1.yaml'), 'prereg/s1.yaml') + prov_html(prov.get('results/raw'), 'results/raw'))}</section>
{after_s1()}
<section class="sec" id="rl" aria-labelledby="h-rl"><div class="sec-head"><h2 id="h-rl">Release-level row</h2></div>
{fig(2, 'Release-level row, one square per trial.', rl_html + legend_html(), prov=prov_html(prov.get('results/raw'), 'results/raw'))}</section>
<section class="sec" id="cal" aria-labelledby="h-cal"><div class="sec-head"><h2 id="h-cal">Calibration</h2><p>{need} P-arm trials per single-node candidate pick the Stage 1 rows by the preregistered rule (<a href="{blob('prereg/s1_selection.yaml')}"><code>prereg/s1_selection.yaml</code></a>). Calibration trials never count in Stage 1.</p></div>
{fig(3, 'Calibration trials per candidate.', cal + cal_legend, prov=prov_html(prov.get('results/raw'), 'results/raw'))}</section>
<section class="sec" id="rows" aria-labelledby="h-rows"><div class="sec-head"><h2 id="h-rows">All ground-truth rows</h2><p>Each row is a closed virtax issue; P and F and the evidence for each are in <a href="{blob('prereg/ground_truth.yaml')}"><code>prereg/ground_truth.yaml</code></a>.</p></div>
{fig(4, 'Every row and why it has or has not run.', rows_html, prov=prov_html(prov.get('prereg/ground_truth.yaml'), 'prereg/ground_truth.yaml'))}</section>
<section class="sec" id="gate" aria-labelledby="h-gate"><div class="sec-head"><h2 id="h-gate">Release gate</h2><p>Each release installed on its own fresh runner, then the lifecycle smoke (<code>matrix/smoke.py</code>): create, capture, start from the point, hibernate, wake, remove. Only usable releases can be P or F.</p></div>
{fig(5, 'Gate matrix: status, install time and smoke step times per release.', gate_html + gate_note, cls='fig-wide', prov=prov_html(prov.get('results/gate/gate.json'), 'results/gate/gate.json'))}</section>
<section class="sec" id="mut" aria-labelledby="h-mut"><div class="sec-head"><h2 id="h-mut">Mutation score of the checker</h2><p>A checker that reports nothing passes every F arm. So <code>tests/test_mutation.py</code> edits legal model histories: each killing mutant is one specific lie that must be reported under its own clause; each equivalent mutant is legal but unusual behaviour that must not be flagged at all. <a href="run.html#mutation">Rerun it in your browser.</a></p></div>
{fig(6, 'Mutants applied, and how many the checker caught under the expected clause.', mut, prov=prov_html(prov.get('results/tables/mutation_score.json'), 'results/tables/mutation_score.json'))}</section>
<section class="sec" id="hist" aria-labelledby="h-hist"><div class="sec-head"><h2 id="h-hist">Full histories</h2><p>Verdicts are kept under <code>results/raw/</code>; the full histories of a finished stage are published as GitHub Release assets, one tar per row and arm with <code>SHA256SUMS</code>, only after every history gives its recorded verdict again (<a href="{blob('scripts/publish-histories.sh')}"><code>scripts/publish-histories.sh</code></a>).</p></div>
{hist_html}</section>
<section class="sec" id="design" aria-labelledby="h-design"><div class="sec-head"><h2 id="h-design">Design numbers</h2><p>Computed at build by <code>stats/power.py</code>, the same functions behind <code>python -m stats.power</code>.</p></div>
{fig(7, f'Holm bars at m = 4, n = {n1}, no F-arm hits: {" / ".join(map(str, bars))}. Per-trial rate q a row needs on P for each bar.', f'<table class="rt rt-small"><thead><tr><th scope="col">Bar (hits of {n1})</th><th scope="col">q for 80% power</th><th scope="col">q for 95% power</th></tr></thead><tbody>{pw}</tbody></table>')}</section>
"""


def legend_html() -> str:
    return ('<ul class="legend" aria-label="Legend"><li><svg width="10" height="10" aria-hidden="true"><rect class="w-hit" width="10" height="10"/></svg>flagged</li>'
            '<li><svg width="10" height="10" aria-hidden="true"><rect class="w-miss" x=".5" y=".5" width="9" height="9"/></svg>valid, not flagged</li>'
            '<li><svg width="10" height="10" aria-hidden="true"><g class="w-void"><rect x=".5" y=".5" width="9" height="9"/><path d="M2 2L8 8"/></g></svg>not valid (harness error or void block)</li>'
            '<li><svg width="10" height="10" aria-hidden="true"><rect class="w-empty" x=".5" y=".5" width="9" height="9"/></svg>not run yet</li>'
            '<li><svg width="26" height="10" aria-hidden="true"><line class="ivl" x1="1" x2="25" y1="5" y2="5"/><circle class="ivd" cx="13" cy="5" r="4"/></svg>rate, Wilson 95%</li>'
            '<li><svg width="10" height="10" aria-hidden="true"><line class="cpl" x1="5" x2="5" y1="1" y2="9"/></svg>Clopper-Pearson upper</li></ul>')


RAMP = {"light": ("#f1f6fd", "#5b8fd3", ("#16181b", "#ffffff")), "dark": ("#161d27", "#2c5b94", ("#e8eaed", "#0f1114"))}


def _rgb(h):
    return [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]


def _lum(c):
    lin = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def heat(v: float) -> str:
    """Cell colours for both themes: the sequential ramp at v, and whichever ink reads best on it (WCAG contrast)."""
    out = []
    for theme, (a, b, inks) in RAMP.items():
        ca, cb = _rgb(a), _rgb(b)
        bg = [x + (y - x) * v for x, y in zip(ca, cb)]
        ink = max(inks, key=lambda i: _contrast(_rgb(i), bg))
        out.append(f"--bg-{theme[0]}:#{''.join(f'{round(x * 255):02x}' for x in bg)};--fg-{theme[0]}:{ink}")
    return ";".join(out)


def gate_matrix(g) -> str:
    rel = g["releases"]
    ops = []
    for r in rel:
        for k in r.get("timings_s", {}):
            if k not in ops:
                ops.append(k)
    rows = [("status", None), ("install_s", "install")] + [(o, o.replace("_", " ")) for o in ops]

    def shade(vals):
        v = [x for x in vals if isinstance(x, (int, float))]
        lo, hi = (min(v), max(v)) if v else (0, 1)
        return lambda x: 0 if hi == lo else (x - lo) / (hi - lo)

    head = "".join(f'<th scope="col"><span>{esc(r["release"])}</span></th>' for r in rel)
    body = []
    for key, label in rows:
        if key == "status":
            cells = "".join(
                f'<td class="st st-{esc(r["status"])}" title="{esc(r["release"])}: {esc(r["status"])}{(": " + esc(r["error"])) if r.get("error") else ""}">'
                f'<span aria-hidden="true">{"✓" if r["status"] == "usable" else "×"}</span><span class="sr-only">{esc(r["status"])}</span></td>' for r in rel)
            body.append(f'<tr><th scope="row">status</th>{cells}</tr>')
            continue
        vals = [(r.get(key) if key == "install_s" else r.get("timings_s", {}).get(key)) for r in rel]
        f = shade(vals)
        cells = "".join(
            f'<td class="hm" style="{heat(f(v))}" title="{esc(r["release"])} {esc(label)}: {v:g} s">'
             f'<span>{(format(v, ".2f") if key != "install_s" else format(v, "g"))}</span></td>'
            if isinstance(v, (int, float)) else f'<td class="na" title="{esc(r["release"])}: not measured"><span aria-hidden="true">–</span><span class="sr-only">not measured</span></td>'
            for r, v in zip(rel, vals))
        body.append(f'<tr><th scope="row">{esc(label)} <span class="u">s</span></th>{cells}</tr>')
    usable = len(g.get("usable", []))
    return (f'<p class="gate-sum"><b>{usable} of {len(rel)}</b> releases usable · not usable: {esc(", ".join(g.get("not_usable", [])) or "none")}. '
            'Cell shade: time within each row; the stronger the shade, the slower. Focus or hover a cell for its release and step.</p>'
            f'<div class="tscroll" tabindex="0" role="region" aria-label="Gate matrix, scrolls sideways"><table class="gate"><thead><tr><th scope="col"><span class="sr-only">measure</span></th>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def mutation_html(ms) -> str:
    docs = mutant_docs()
    eq_docs = equivalent_text()
    order = {c: i for i, c in enumerate(["I1a", "I1b", "I1c", "I1d", "I2a", "I2b", "I2c", "I2d", "I3a", "I3b", "I3c", "I3d", "I4a", "I4b", "I4c", "I5", "I6a", "I6a'", "I6b", "I6c"])}
    k = ms["killing"]
    rows = sorted(k["per_mutant"].items(), key=lambda kv: int(kv[0][1:]))
    kr = []
    for name, r in rows:
        frac = r["caught_right_clause"] / r["applied"] if r["applied"] else 0
        other = " ".join(f'<span class="chip chip-o" title="also reported in {n} of {r["applied"]}">{esc(c)} ×{n}</span>' for c, n in sorted(r["other_clauses_seen"].items()))
        kr.append(f'<tr><th scope="row"><code>{esc(name)}</code></th><td><code>{esc(r["expected_clause"])}</code></td><td>{md_inline(re.sub(r"^I\d[a-z]?'?: ", "", docs.get(name, "")))}</td>'
                  f'<td class="caught"><span class="meter" style="--f:{frac:.4f}" aria-hidden="true"></span><span class="num">{r["caught_right_clause"]}/{r["applied"]}</span></td><td>{other}</td></tr>')
    e = ms["equivalent"]
    er = []
    for name, r in sorted(e["per_mutant"].items()):
        cl = " ".join(f'<span class="chip chip-crit">{esc(c)} ×{n}</span>' for c, n in r["clauses"].items())
        er.append(f'<tr><th scope="row"><code>{esc(name)}</code></th><td>{md_inline(eq_docs.get(name, ""))}</td>'
                  f'<td class="num">{r["flagged"]}/{r["applied"]}</td><td>{cl}</td></tr>')
    score = k.get("score")
    return (f'<div class="mut-sum"><div><span class="big">{k["caught_right_clause"]}/{k["applied"]}</span><span class="lab">killing mutants caught under the expected clause ({len(k["per_mutant"])} classes)</span></div>'
            f'<div><span class="big">{e["flagged"]}/{e["applied"]}</span><span class="lab">equivalent mutants flagged ({len(e["per_mutant"])} classes)</span></div>'
            f'<div><span class="big">{ms["base_histories"]}</span><span class="lab">base histories, all clean</span></div></div>'
            f'<p class="dim">Source: {esc(ms["source"])}.{" Score " + format(score, ".3f") + "." if score is not None else ""}</p>'
            '<h3 class="tbl-h">Killing mutants</h3>'
            '<div class="tscroll"><table class="rt rt-mut"><thead><tr><th scope="col">Mutant</th><th scope="col">Must report</th><th scope="col">Change</th>'
            f'<th scope="col">Caught</th><th scope="col">Also reported</th></tr></thead><tbody>{"".join(kr)}</tbody></table></div>'
            '<h3 class="tbl-h">Equivalent mutants</h3>'
            '<div class="tscroll"><table class="rt rt-mut"><thead><tr><th scope="col">Mutant</th><th scope="col">Legal behaviour</th><th scope="col">Flagged</th><th scope="col">Clauses</th></tr></thead>'
            f'<tbody>{"".join(er)}</tbody></table></div>')


def viewer_page(build) -> str:
    return f"""
<h1 class="sr-only" id="h1">History viewer</h1>
<div class="vw" data-viewer>
  <div class="vw-bar" role="toolbar" aria-label="History">
    <label class="fld"><span class="lab">History</span><select data-sample aria-describedby="vw-kind"></select></label>
    <label class="act file">[ Open file… ]<input type="file" accept=".jsonl,.gz,.json,application/json" multiple data-file></label>
    <span class="vw-kind" id="vw-kind" data-kind></span>
    <span class="vw-sp"></span>
    <div class="zoom" role="group" aria-label="Zoom">
      <button type="button" data-zoom="in" aria-label="Zoom in">+</button><button type="button" data-zoom="out" aria-label="Zoom out">−</button><button type="button" data-zoom="fit">Fit</button>
    </div>
    <button type="button" class="act" data-view-table aria-pressed="false">[ Table view ]</button>
  </div>
  <div class="vw-descw"><p class="vw-desc clamp" data-desc>Loading the history…</p></div>
  <div class="vw-main">
    <aside class="vw-side" aria-label="Lineage and filters">
      <section><h2 class="lab">Lineage</h2><div class="tree" data-tree></div></section>
      <section><h2 class="lab">Show</h2><div class="filters" data-filters></div>
        <label class="search"><span class="sr-only">Find record by id, machine or kind</span><input type="search" placeholder="Find id, machine, op, kind" data-search></label></section>
    </aside>
    <div class="vw-stage">
      <div class="vw-canvas" id="tl" data-stage tabindex="0" role="application" aria-roledescription="timeline" aria-label="History timeline. Arrow keys move between records, Enter inspects, plus and minus zoom, zero fits." aria-describedby="vw-help">
        <canvas data-canvas></canvas>
        <div class="tip" data-tip hidden></div>
        <div class="drop" data-drop hidden><p>Drop a history: <code>seed.jsonl</code> or <code>seed.jsonl.gz</code>, with its <code>seed.env.json</code> if you have it.</p></div>
      </div>
      <div class="vw-over"><canvas data-over aria-hidden="true"></canvas></div>
      <p class="vw-help" id="vw-help">Drag to pan · <kbd>Ctrl</kbd>/<kbd>⌘</kbd> + wheel or pinch to zoom · wheel scrolls lanes · click a record to inspect · drag on the strip below to choose a window.</p>
      <div class="vw-table" data-table hidden></div>
    </div>
    <aside class="vw-right" aria-label="Violations and record">
      <section class="viol"><h2 class="lab">Checker verdict</h2><div data-verdict></div></section>
      <section class="insp"><h2 class="lab">Record</h2><div data-inspect><p class="dim">Select a record on the timeline.</p></div></section>
    </aside>
  </div>
  <p class="sr-only" aria-live="polite" data-announce></p>
</div>
"""


def run_page(build, bundle) -> str:
    tests = bundle["tests"]
    browser = [t for t in tests if t["browser"] and not t["slow"]]
    ci_only = [t for t in tests if not t["browser"]]
    tl = "".join(f'<li><label><input type="checkbox" value="{esc(t["path"])}"{"" if t.get("long") else " checked"} data-test> <code>{esc(t["path"])}</code>'
                 f'{" <span class=dim>Hypothesis, about 1 to 2 min</span>" if t.get("long") else ""}</label></li>' for t in browser)
    ci = "".join(f'<li><code>{esc(t["path"])}</code> <span class="dim">imports {esc(", ".join(t["needs"]))}</span></li>' for t in ci_only)
    return f"""
<section class="page-head" aria-labelledby="h1"><p class="lab eyebrow">Run it yourself</p><h1 id="h1">The same Python, in your browser</h1>
<p class="lede">The checker below is the repository's <code>checker/</code> package, copied byte for byte at build and run by <a href="https://pyodide.org/">Pyodide</a> {esc(PYODIDE)} (CPython compiled to WebAssembly). Nothing is rewritten in JavaScript. The first run downloads the Python runtime once, about 12 MB.</p>
<nav class="toc" aria-label="On this page"><ol><li><a href="#check">Check a history</a></li><li><a href="#tests">Run the tests</a></li><li><a href="#mutation">Reproduce the mutation score</a></li><li><a href="#kvm">Real trials on KVM</a></li></ol></nav></section>

<div class="py-status" data-py-status role="status" aria-live="polite"><span class="dot" aria-hidden="true"></span><span data-py-text>Python runtime not loaded. It loads when you press a Run button.</span></div>

<section class="sec" id="check" aria-labelledby="h-check"><div class="sec-head"><h2 id="h-check">Check a history</h2><p><code>checker.check(store.history.fix_lineage(store.history.read_history(path)), env, params)</code>, with <code>params</code> from the history's env stamp (what the runner checked with), else <code>prereg/prereg.yaml</code>: the exact call <code>store.history.verify</code> makes.</p></div>
<div class="panel">
  <div class="row">
    <label class="fld"><span class="lab">History</span><select data-run-sample></select></label>
    <label class="act file">[ Or open your own… ]<input type="file" accept=".jsonl,.gz,.json" multiple data-run-file></label>
    <button type="button" class="btn" data-run-check>Run the checker</button>
  </div>
  <div data-check-out class="out" aria-live="polite"></div>
</div></section>

<section class="sec" id="tests" aria-labelledby="h-tests"><div class="sec-head"><h2 id="h-tests">Run the checker's tests</h2><p><code>pytest</code> on the repository's own test files. Hypothesis, which the property test needs, is installed from PyPI on first use.</p></div>
<div class="panel">
  <fieldset class="tests-pick"><legend class="lab">Test files</legend><ul>{tl}</ul></fieldset>
  <label class="opt"><input type="checkbox" data-scipy> Load SciPy too, so <code>tests/test_stats.py</code> runs its cross-checks against <code>scipy.stats</code> instead of skipping them (about 30 MB more)</label>
  <div class="row"><button type="button" class="btn" data-run-tests>Run the tests</button><span class="tcount" data-tcount></span></div>
  <ol class="tlist" data-tlist aria-live="polite"></ol>
  <details class="ci-only"><summary>Test files that run only in CI ({len(ci_only)})</summary><p>These drive a live cluster path (the recorder's TCP server, the driver, the runner) and need modules the browser bundle leaves out. They run in <a href="{GH}/actions/workflows/ci.yml"><code>ci.yml</code></a> on every push.</p><ul>{ci}</ul></details>
</div></section>

<section class="sec" id="mutation" aria-labelledby="h-mut"><div class="sec-head"><h2 id="h-mut">Reproduce the mutation score</h2><p><code>tests/test_mutation.py</code>: 60 model histories, every killing and equivalent mutant, about a thousand checker runs. It takes a minute or two here. The result is compared with the repository's <code>results/tables/mutation_score.json</code>.</p></div>
<div class="panel"><div class="row"><button type="button" class="btn" data-run-mutation>Run the mutation test</button></div><div data-mut-out class="out" aria-live="polite"></div></div></section>

<section class="sec" id="kvm" aria-labelledby="h-kvm"><div class="sec-head"><h2 id="h-kvm">Real trials need KVM</h2><p>A trial installs a virtax release, boots probe machines and injects faults. That needs <code>/dev/kvm</code>, sudo and Linux 6.17 or later, so it runs on GitHub's hosted <code>ubuntu-26.04</code> runners, which have nested KVM. A fork needs no secrets: images go to the public ttl.sh registry.</p></div>
<div class="panel kvm">
<ol class="steps big">
  <li><a href="{GH}/fork">Fork the repository</a> on GitHub.</li>
  <li>In your fork, open the <b>Actions</b> tab and press <b>I understand my workflows, go ahead and enable them</b>.</li>
  <li>Open <b>campaign</b> (<a href="{GH}/actions/workflows/campaign.yml"><code>campaign.yml</code></a>), press <b>Run workflow</b>, choose stage <code>quick</code>. It runs row #2058 with 2 seeds on its P release and 2 on its F release, about 15 minutes. The run summary says how many trials were flagged per arm.</li>
  <li>Or run one block with <a href="{GH}/actions/workflows/trial.yml"><code>trial.yml</code></a>: inputs <code>row</code>, <code>arm</code>, <code>release</code>, <code>seeds</code>.</li>
  <li>Download the artifact from the run page (or <code>gh run download &lt;run id&gt; -R &lt;you&gt;/virtax-backsight</code>), then open its <code>.jsonl.gz</code> in the <a href="viewer.html">viewer</a> or <a href="#check">check it above</a>.</li>
</ol>
<p>Exact commands for every stage, gate to campaign: <a href="{blob('docs/reproduce.md')}"><code>docs/reproduce.md</code></a>.</p>
</div></section>
"""


def not_found(build) -> str:
    return ('<section class="page-head"><p class="lab eyebrow">404</p><h1 id="h1">No page at this address</h1>'
            '<p class="lede">The site has four pages: <a href="index.html">Overview</a>, <a href="results.html">Results</a>, '
            '<a href="viewer.html">History viewer</a> and <a href="run.html">Run it yourself</a>.</p></section>')


# --------------------------------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(SITE, "_site"))
    ap.add_argument("--no-api", action="store_true", help="skip the GitHub API lookup of workflow runs")
    a = ap.parse_args()
    out = a.out
    if os.path.isdir(out):
        shutil.rmtree(out)
    shutil.copytree(os.path.join(SITE, "src"), out)
    use_api = not a.no_api

    head = sh("git", "log", "-1", "--format=%H%x1f%cI")
    sha, date = (head.split("\x1f") + [""])[:2]
    build = {"sha": sha, "short": sha[:7], "date": date[:10], "run_id": os.environ.get("GITHUB_RUN_ID")}
    params = load_params()

    res = results_data()
    prov = {p: provenance(p, use_api) for p in ("results/gate/gate.json", "results/tables/mutation_score.json",
                                                 "prereg/ground_truth.yaml", "prereg/s1.yaml", "results/raw")}
    if not glob.glob(os.path.join(ROOT, "results", "raw", "**", "*.verdict.json"), recursive=True):
        prov["results/raw"] = None
    prov["releases"] = campaign_releases(use_api)
    docs = clause_docs()
    why = why_lines()
    smp = samples(out, params)
    bundle = py_bundle(out)
    ms = res["mutation"]

    data = os.path.join(out, "data")
    os.makedirs(data, exist_ok=True)
    # each sample's violation list ships beside its history and is fetched with it; site.json keeps the counts
    light = []
    for s in smp:
        vf = f"data/samples/{s['id']}.violations.json"
        with open(os.path.join(out, vf), "w", encoding="utf-8") as f:
            json.dump(s["violations"], f, separators=(",", ":"), sort_keys=True)
        counts = {}
        for v in s["violations"]:
            counts[v["clause"]] = counts.get(v["clause"], 0) + 1
        light.append({**{k: x for k, x in s.items() if k != "violations"}, "violations_file": vf,
                      "nviol": len(s["violations"]), "vclauses": counts})
    meta = {"build": build, "repo": GH, "branch": BRANCH, "clauses": docs, "why": why,
            "samples": light, "params": params, "py": bundle,
            "schema": blob("docs/history-schema.md")}
    with open(os.path.join(data, "site.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, separators=(",", ":"), sort_keys=True)

    pages = {
        "index.html": ("Backsight: a history checker for virtax", "Backsight records what a virtax guest saw under lifecycle operations and faults, and checks it against six invariants.",
                       overview(res, build, docs, why, ms, smp), ("js/hero.js",)),
        "results.html": ("Results · Backsight", "Stage 1, held-out, block-level, API baseline, exploratory, calibration, release gate and mutation score, generated from the repository's results.",
                         results_page(res, build, prov), ("js/results.js",)),
        "viewer.html": ("History viewer · Backsight", "Open a Backsight history as synchronised swimlanes with the checker's violations on the records they cite.",
                        viewer_page(build), ("js/viewer-page.js",)),
        "run.html": ("Run it yourself · Backsight", "Run the Backsight checker and its tests in the browser with Pyodide.",
                     run_page(build, bundle), ("js/run.js",)),
        "404.html": ("Not found · Backsight", "Page not found.", not_found(build), ()),
    }
    for name, (title, desc, body, scripts) in pages.items():
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(page(name, title, desc, body, build, scripts))
    open(os.path.join(out, ".nojekyll"), "w").close()
    print(f"built {len(pages)} pages, {len(smp)} histories, {len(bundle['files'])} python files -> {out}")
    for s in smp:
        print(f"  {s['id']:<24} {s['records']:>6} records  {[v['clause'] for v in s['violations']][:8]}")


if __name__ == "__main__":
    main()
