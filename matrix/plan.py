"""Campaign plan: one GitHub Actions job per block of a measurement-queue step, and the merge of their results.

    python -m matrix.plan plan STAGE [--seeds K] [--github-output FILE]   blocks still to run, as a job matrix
    python -m matrix.plan status STAGE [--seeds K]                        every block's state and void count
    python -m matrix.plan collect STAGE [--seeds K] DIR...               merge block artifacts into results/raw,
                                                                          void, write results/raw/<STEP>-campaign.json
STAGE is cal (calibration), s1 (Stage 1) or quick: row #2058, 2 seeds on each of its P and F releases, a look at the
whole pipeline that never touches the experiment (its results go to results/quick/raw, which no table reads).

The blocks are matrix/runner.py:plan's, in its order: per row, arms alternate block by block (P, F, P, F ...), so jobs
started in matrix order interleave the arms in time and a drifting runner pool hits both. Each block is one job on a
fresh runner (prereg/s1_selection.yaml: "each block a fresh runner install"). Seeds are the runner's too: block b of any
row and arm runs lines b*size .. b*size+size-1 of prereg/seeds.txt, which is what its header preregisters ("trial j of
any (row, arm) uses line j; P and F use the same seeds").

A block's state comes from results/raw alone, so a campaign resumes from whatever tree it is started on:
  done      it has results in its trial dir and is not void
  pending   nothing in its trial dir (never run, or voided and due again): the plan schedules it
  not_run   voided MAX_RERUNS + 1 times; reported as 'not run' (s1_selection.yaml), never scheduled again
collect voids, as `runner step` does: a block whose trials with a harness error or no verdict exceed void_fraction of its
seeds is moved to results/raw/void/ by runner.void_block and counted; the next campaign runs it on a fresh runner.
--seeds K shrinks every block to its first K seeds (a smoke run of the campaign machinery, not the experiment).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

from matrix import runner
from store import history

STEPS = {"cal": "CAL", "s1": "S1", "quick": "QUICK"}
TITLES = {"CAL": "Calibration", "S1": "Stage 1", "QUICK": "Quick check"}
QUICK = {"rows": ["2058"], "arms": ["P", "F"], "n": 2, "block": 2}  # one P and one F job, ~10 min each
QUICK_RAW = os.path.join(runner.ROOT, "results", "quick", "raw")
TRIAL_FILES = (".jsonl", ".env.json", ".verdict.json")


def load(step: str, seeds: int | None, prereg: str, run: str) -> dict:
    cfg = runner.load_config(prereg, run)
    if step == "QUICK":
        cfg["queue"]["QUICK"] = dict(QUICK)
    spec = cfg["queue"][step]
    if seeds is not None:
        if not 1 <= seeds <= int(spec["block"]):
            raise SystemExit(f"--seeds must be 1..{spec['block']} (the block size), got {seeds}")
        cfg["queue"][step] = {**spec, "n": seeds, "block": seeds}
    return cfg


def blocks(cfg: dict, gate: dict, step: str) -> dict:
    """runner.plan's blocks, each with `first`: the seeds.txt line (0-based) its seeds start at."""
    try:
        p = runner.plan(cfg, gate, step)
    except FileNotFoundError as e:  # S1 before prereg/s1.yaml is committed
        raise SystemExit(f"step {step}: {e.filename} is missing (committed after calibration)") from None
    seeds = runner.seeds_of(cfg)
    if len(set(seeds)) != len(seeds):
        raise SystemExit("prereg/seeds.txt has a repeated seed: a block's seeds would not name its trials")
    for blk in p["blocks"]:
        blk["first"] = seeds.index(blk["seeds"][0])
        assert seeds[blk["first"]:blk["first"] + len(blk["seeds"])] == blk["seeds"], blk
    return p


def _files(d: str) -> set[str]:
    return set(os.listdir(d)) if os.path.isdir(d) else set()


def assess(cfg: dict, blk: dict, raw: str) -> dict:
    """What results/raw holds for one block: trials present, harness errors, voids so far, and its state."""
    here = _files(history.trial_dir(raw, blk["row"], blk["arm"], blk["release"]))
    present = [s for s in blk["seeds"] if any(f"{s}{x}" in here for x in TRIAL_FILES)]
    errors, flagged, clauses = 0, 0, set()
    for s in blk["seeds"]:
        try:
            with open(os.path.join(history.trial_dir(raw, blk["row"], blk["arm"], blk["release"]), f"{s}.verdict.json"),
                      encoding="utf-8") as f:
                v = json.load(f)
            errors += bool(v.get("harness_error") or v.get("void"))
            found = {str(x.get("clause")) for x in v.get("violations") or []}
            flagged += bool(found) and not v.get("harness_error")
            clauses |= found
        except FileNotFoundError:
            errors += 1  # no verdict: the trial never finished (job killed, runner lost), a harness error
    void_root = os.path.join(raw, "void")
    prefix = f"{blk['row']}-{blk['arm']}-{blk['release']}-b"
    names = {f"{s}{x}" for s in blk["seeds"] for x in TRIAL_FILES}
    voids = sum(1 for d in sorted(_files(void_root))
                if d.startswith(prefix) and _files(os.path.join(void_root, d)) & names)
    if present:
        state = "void_due" if errors / len(blk["seeds"]) > float(cfg.get("void_fraction", 0.10)) else "done"
    else:
        errors, flagged, clauses = 0, 0, set()
        state = "not_run" if voids > runner.MAX_RERUNS else "pending"
    return {"block": blk["block"], "row": blk["row"], "arm": blk["arm"], "release": blk["release"],
            "first": blk["first"], "seeds": len(blk["seeds"]), "present": len(present), "harness_errors": errors,
            "flagged": flagged, "clauses": sorted(clauses), "voids": voids, "state": state}


def strays(p: dict, raw: str) -> list[str]:
    """Trial files in this step's trial dirs that belong to no block: they would be counted without being planned."""
    planned: dict[str, set[int]] = {}
    for blk in p["blocks"]:
        planned.setdefault(history.trial_dir(raw, blk["row"], blk["arm"], blk["release"]), set()).update(blk["seeds"])
    out = []
    for d, seeds in sorted(planned.items()):
        for f in sorted(_files(d)):
            stem = next((f[:-len(x)] for x in TRIAL_FILES if f.endswith(x)), None)
            if stem is not None and not (stem.isdigit() and int(stem) in seeds):
                out.append(os.path.join(d, f))
    return out


def status(cfg: dict, p: dict, raw: str) -> dict:
    rows = [assess(cfg, blk, raw) for blk in p["blocks"]]
    totals = {s: sum(r["state"] == s for r in rows) for s in ("done", "pending", "not_run", "void_due")}
    totals["voided_blocks"] = sum(r["voids"] for r in rows)
    return {"step": p["step"], "blocks": rows, "totals": totals, "not_runnable": p["not_runnable"],
            "strays": strays(p, raw)}


def check_clean(st: dict) -> None:
    if st["strays"]:
        raise SystemExit("trial files outside every planned block (move them out of results/raw):\n  "
                         + "\n  ".join(st["strays"]))
    due = [r["block"] for r in st["blocks"] if r["state"] == "void_due"]
    if due:
        raise SystemExit(f"blocks {due} exceed void_fraction but are not voided yet: run scripts/collect.sh first")


def markdown(st: dict) -> str:
    """The step summary: plain sentences first, then one line per block."""
    t, rows = st["totals"], st["blocks"]
    words = {"done": "finished", "pending": "still to run", "not_run": "not run (voided too often)",
             "void_due": "over the harness-error limit, not yet voided"}
    out = [f"## {TITLES.get(st['step'], st['step'])}", "",
           f"{t['done']} of {len(rows)} blocks finished, {t['pending']} still to run, {t['not_run']} not run; "
           f"{t['voided_blocks']} block runs were voided (more than the allowed share of harness errors) and "
           "are run again on a fresh runner.", ""]
    for r in rows:
        if r["present"]:
            valid = r["seeds"] - r["harness_errors"]  # a missing verdict counts as a harness error
            out.append(f"- Row #{r['row']}, arm {r['arm']} (virtax {r['release']}), seeds {r['first']}-"
                       f"{r['first'] + r['seeds'] - 1}: {r['flagged']} of {valid} valid trials flagged"
                       + (f" ({', '.join(r['clauses'])})" if r["clauses"] else "")
                       + f", {r['harness_errors']} harness errors; {words[r['state']]}.")
    for r in st["not_runnable"]:
        out.append(f"- Row #{r['row']} not run: release {', '.join(r['not_usable'])} did not pass the install gate.")
    out += ["", "| block | row | arm | release | seeds | present | harness errors | flagged | voids | state |",
            "|---:|---|---|---|---|---:|---:|---:|---:|---|"]
    for r in rows:
        out.append(f"| {r['block']} | #{r['row']} | {r['arm']} | {r['release']} | {r['first']}..{r['first'] + r['seeds'] - 1}"
                   f" | {r['present']} | {r['harness_errors']} | {r['flagged']} | {r['voids']} | {r['state']} |")
    return "\n".join(out) + "\n"


def job_matrix(p: dict, st: dict) -> list[dict]:
    pending = {r["block"] for r in st["blocks"] if r["state"] == "pending"}
    return [{"block": b["block"], "row": b["row"], "arm": b["arm"], "release": b["release"],
             "first": str(b["first"]), "seeds": str(len(b["seeds"]))} for b in p["blocks"] if b["block"] in pending]


# --- collect -------------------------------------------------------------------------------------------------------
def raw_of(d: str) -> str | None:
    """A block artifact holds raw/ (its root is results/); a campaign artifact holds results/raw/. A block whose job
    stopped before any trial uploads no raw/: it has nothing to merge and stays pending."""
    if not os.path.isdir(d):
        raise SystemExit(f"{d}: not a directory")
    for cand in (os.path.join(d, "results", "raw"), os.path.join(d, "raw")):
        if os.path.isdir(cand):
            return cand
    print(f"{d}: no results/raw/ or raw/ inside, nothing to merge", file=sys.stderr)
    return None


def merge(src: str, raw: str) -> int:
    """Copy src's trial files into raw. Never overwrites: a file already there must be identical. hashes.json files
    (runner.check_hash) are unioned, and a seed whose schedule hash differs is refused."""
    copied = 0
    for dirpath, _, files in os.walk(src):
        rel = os.path.relpath(dirpath, src)
        for f in files:
            if rel == "." and f.endswith("-campaign.json"):
                continue  # regenerated by collect
            a, b = os.path.join(dirpath, f), os.path.normpath(os.path.join(raw, rel, f))
            os.makedirs(os.path.dirname(b), exist_ok=True)
            if f == "hashes.json":
                mine, theirs = runner.load_json(b, {}), runner.load_json(a, {})
                bad = {k for k in mine.keys() & theirs.keys() if mine[k] != theirs[k]}
                if bad:
                    raise SystemExit(f"{b}: schedule hash differs for seeds {sorted(bad)}")
                runner.dump_json(b, {**mine, **theirs})
            elif os.path.exists(b):
                with open(a, "rb") as x, open(b, "rb") as y:
                    if x.read() != y.read():
                        raise SystemExit(f"{b} exists with other content than {a}: refusing to overwrite a result")
            else:
                shutil.copy2(a, b)
                copied += 1
    return copied


def void_pass(cfg: dict, p: dict, raw: str) -> list[dict]:
    voided = []
    for blk in p["blocks"]:
        r = assess(cfg, blk, raw)
        if r["state"] == "void_due":
            voided.append({**r, "moved_to": os.path.relpath(runner.void_block(blk, raw), raw).replace(os.sep, "/")})
    return voided


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("plan", "status", "collect"))
    ap.add_argument("stage", choices=sorted(STEPS))
    ap.add_argument("dirs", nargs="*", help="collect: downloaded artifact directories")
    ap.add_argument("--seeds", type=int, help="smoke run: only the first K seeds of every block")
    ap.add_argument("--prereg", default=os.path.join(runner.ROOT, "prereg", "prereg.yaml"))
    ap.add_argument("--run", default=os.path.join(runner.ROOT, "matrix", "run.yaml"))
    ap.add_argument("--gate", default=os.path.join(runner.ROOT, "results", "gate", "gate.json"))
    ap.add_argument("--raw", help="results tree (default results/raw, results/quick/raw for quick)")
    ap.add_argument("--github-output", help="plan: append matrix= and count= to this file")
    a = ap.parse_args(argv)
    if a.dirs and a.cmd != "collect":
        ap.error("directories are only for collect")
    step = STEPS[a.stage]
    a.raw = a.raw or (QUICK_RAW if step == "QUICK" else runner.RAW)
    cfg = load(step, a.seeds, a.prereg, a.run)
    gate = runner.load_json(a.gate)
    if gate is None:
        raise SystemExit(f"{a.gate} is missing: run the gate (matrix/gate.py) first")
    p = blocks(cfg, gate, step)
    if a.cmd == "collect":
        copied = sum(merge(src, a.raw) for src in map(raw_of, a.dirs) if src)
        voided = void_pass(cfg, p, a.raw)
        st = status(cfg, p, a.raw)
        st.update(seeds_per_block_override=a.seeds, voided_now=voided)
        runner.dump_json(os.path.join(a.raw, f"{step}-campaign.json"), st)
        print(f"merged {copied} files from {len(a.dirs)} artifacts; voided {len(voided)} blocks now", file=sys.stderr)
        print(markdown(st))
        return 1 if st["strays"] else 0
    st = status(cfg, p, a.raw)
    if a.cmd == "status":
        print(markdown(st))
        return 0
    check_clean(st)
    jobs = job_matrix(p, st)
    if len(jobs) > 256:
        raise SystemExit(f"{len(jobs)} blocks exceed GitHub's 256 jobs per matrix")
    print(markdown(st), file=sys.stderr)
    print(json.dumps(jobs, indent=2))
    if a.github_output:
        with open(a.github_output, "a", encoding="utf-8") as f:
            f.write(f"matrix={json.dumps({'include': jobs}, separators=(',', ':'))}\ncount={len(jobs)}\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as e:
        if isinstance(e.code, str) and os.environ.get("GITHUB_ACTIONS"):
            print(f"::error title=matrix/plan.py::{e.code.splitlines()[0]}")  # shown on the run page, not only the log
        raise
