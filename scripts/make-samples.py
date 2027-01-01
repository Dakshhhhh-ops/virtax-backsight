#!/usr/bin/env python3
"""Build results/samples/: a few finalized histories small enough to commit, for the site's history viewer.

    python3 scripts/make-samples.py --raw DIR...   campaign trials (results/raw trees or downloaded trial artifacts)
    python3 scripts/make-samples.py --smoke RUN DIR  one trial.yml run's downloaded artifacts (`gh run download RUN`), kind smoke
    python3 scripts/make-samples.py --liars        the liar self-tests (Linux, built probe: tests/test_liars_e2e.py)

Any can be given at once; each run rewrites the samples of the sources it is given (for --smoke, of that run) and
keeps the others.
Selection from --raw, per row/arm/release: the clean trial with the most probe records, and for each distinct set of
violated clauses its smallest flagged trial. Harness errors and trials without probe records are not samples.
Every sample is finalized (store/history.py: compact + gzip) and its verdict recomputed on the finalized file;
tests/test_history_store.py holds the folder to its budget and every sample to its verdict.

Format (results/samples/):
    index.json              {"budget_bytes", "samples": [{id, kind (campaign|smoke|liar), title, source, row, arm,
                             release, seed, run (smoke: the trial.yml run id), clauses (sorted violated clause ids), violations, records, bytes,
                             history, env, verdict, shrunk}]}  (history/env/verdict: file names in this folder)
    <id>.jsonl.gz           the history, one JSON record per line, gzip (docs/history-schema.md)
    <id>.env.json           the env stamp; `params` holds the thresholds the verdict was computed with
    <id>.verdict.json       {"harness_error", "violations": [{clause, record_ids, detail}]}
No sample is shrunk: shrink/ is not yet wired to replays on virtax (docs/limits.md section 4), and a liar run is
already one minimal schedule.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import checker  # noqa: E402
from store import history as H  # noqa: E402

OUT = os.path.join(ROOT, "results", "samples")
BUDGET = 20 * 1024 * 1024  # tests/test_history_store.py SAMPLE_BUDGET


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
        f.write("\n")


def put(sid, records, env, meta, harness_error=None):
    """Write one sample: compacted history, env, verdict recomputed on what is written."""
    hist = os.path.join(OUT, sid + H.GZ)
    H.write_history(hist, H.compact(records))
    H.write_env(hist, env)
    v = checker.check(H.fix_lineage(H.read_history(hist)), env, env["params"])
    save(H.verdict_path(hist), {"harness_error": harness_error, "violations": v})
    meta.update(id=sid, clauses=sorted({x["clause"] for x in v}), violations=len(v),
                records=sum(1 for _ in H.iter_history(hist)), bytes=os.path.getsize(hist),
                history=sid + H.GZ, env=sid + ".env.json", verdict=sid + ".verdict.json", shrunk=False)
    return meta


def from_raw(dirs, run=None):
    """Campaign trials, or with `run` the trials of one trial.yml smoke run (calibration has not started)."""
    groups = {}
    for p in H.histories(dirs):
        parts = os.path.normpath(p).split(os.sep)
        if "void" in parts or "replay" in parts or not os.path.exists(H.verdict_path(p)):
            continue
        row, arm, release = parts[-4:-1]
        groups.setdefault((row, arm, release), []).append(p)
    out = []
    for (row, arm, release), paths in sorted(groups.items()):
        clean, flagged = None, {}
        for p in paths:
            v = load(H.verdict_path(p))
            if v.get("harness_error"):
                continue
            n_probe = sum(r.get("src") == "probe" for r in H.iter_history(p))
            if not n_probe:
                continue
            clauses = tuple(sorted({x["clause"] for x in v.get("violations") or []}))
            size = os.path.getsize(H.stored(p))
            if not clauses:
                clean = max(clean or (n_probe, p), (n_probe, p))
            elif clauses not in flagged or size < flagged[clauses][0]:
                flagged[clauses] = (size, p)
        for p in ([clean[1]] if clean else []) + [p for _, p in sorted(flagged.values())]:
            seed = os.path.basename(H.stem(p))
            env = H.read_env(p)
            if "params" not in env:
                continue  # a stamp without its thresholds cannot reproduce its verdict
            meta = {"kind": "campaign", "title": f"row #{row}, arm {arm}, virtax {release}, seed {seed}",
                    "source": "matrix/runner.py on a GitHub runner (nested KVM, one-server virtax)",
                    "row": row, "arm": arm, "release": release, "seed": int(seed)}
            if run is not None:
                meta.update(kind="smoke", run=int(run), source=meta["source"] + f", trial.yml smoke run {run}")
            sid = f"{row}-{arm}-{release}-{seed}" + (f"-r{run}" if run is not None else "")
            out.append(put(sid, H.read_history(p), env, meta,
                load(H.verdict_path(p)).get("harness_error")))
    return out


def from_liars():
    import test_liars_e2e as L

    if not (sys.platform.startswith("linux") and L.BIN and os.path.exists(L.BIN)):
        raise SystemExit("--liars needs Linux and a built probe (cargo build in probe/, or BACKSIGHT_PROBE_BIN)")
    cases = [("honest-" + t.__name__.replace("_trial", ""), t, "") for t in (L.wake_trial, L.sfp_trial, L.twins_trial)]
    cases += [(lie, t, lie) for lie, (t, _) in sorted(L.LIES.items())]
    out = []
    for name, trial, lie in cases:
        tmp = tempfile.mkdtemp(prefix="backsight-sample-")
        try:
            trial(tmp, lie) if lie else trial(tmp)
            path = os.path.join(tmp, "h.jsonl")
            env = {**H.read_env(path), "params": L.params()}
            out.append(put(f"liar-{name}", H.read_history(path), env, {
                "kind": "liar", "title": f"liar mode {lie}" if lie else f"honest probe, {trial.__name__}",
                "source": "tests/test_liars_e2e.py: the real probe binary, a stand-in host service and the real "
                          "recorder on loopback; ops and events are the test's record of what it did (not virtax)",
                "row": None, "arm": "self-test", "release": None, "seed": None}))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--raw", nargs="*", default=[])
    ap.add_argument("--smoke", nargs=2, action="append", default=[], metavar=("RUN", "DIR"))
    ap.add_argument("--liars", action="store_true")
    a = ap.parse_args(argv)
    if not a.raw and not a.liars and not a.smoke:
        ap.error("give --raw DIR..., --smoke RUN DIR and/or --liars")
    os.makedirs(OUT, exist_ok=True)
    ix = os.path.join(OUT, "index.json")
    old = load(ix)["samples"] if os.path.exists(ix) else []
    redo = ({"campaign"} if a.raw else set()) | ({"liar"} if a.liars else set())
    runs = {int(r) for r, _ in a.smoke}
    gone = lambda s: s["kind"] in redo or (s["kind"] == "smoke" and s.get("run") in runs)  # noqa: E731
    for s in old:
        if gone(s):
            for k in ("history", "env", "verdict"):
                if os.path.exists(os.path.join(OUT, s[k])):
                    os.remove(os.path.join(OUT, s[k]))
    new = ((from_raw(a.raw) if a.raw else []) + [s for r, d in a.smoke for s in from_raw([d], r)]
           + (from_liars() if a.liars else []))
    samples = sorted([s for s in old if not gone(s)] + new,
                     key=lambda s: (s["kind"] == "liar", s["kind"] != "campaign", bool(s["clauses"]), s["id"]))
    for s in samples:
        assert re.fullmatch(r"[A-Za-z0-9.+-]+", s["id"]), s["id"]
    total = sum(os.path.getsize(os.path.join(OUT, s[k])) for s in samples for k in ("history", "env", "verdict"))
    save(ix, {"budget_bytes": BUDGET, "samples": samples})
    print(f"{len(samples)} samples, {total} bytes (budget {BUDGET})")
    return 0 if total < BUDGET else 1


if __name__ == "__main__":
    sys.exit(main())
