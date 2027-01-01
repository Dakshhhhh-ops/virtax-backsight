"""Campaign plan: one GitHub Actions job per block of a measurement-queue step, and the merge of their results.

    python -m matrix.plan plan STAGE [--seeds K] [--github-output FILE]   blocks still to run, as a job matrix
    python -m matrix.plan status STAGE [--seeds K]                        every arm's state, in plain words
    python -m matrix.plan collect STAGE [--seeds K] DIR...               merge artifacts, void, write <STEP>-campaign.json

STAGE is cal (calibration), s1 (Stage 1) or quick: row #2058, 2 seeds on each of its P and F releases, a look at the
whole pipeline. quick and any --seeds K run (the first K seeds per arm, a smoke test of the machinery) are not the
experiment: they use results/quick/ as their root, which no table reads and which is never committed.

What to run comes from the results alone, so a campaign resumes from whatever tree it starts on. Per (row, arm,
release) the preregistered top-up rule (matrix/seeds.py:top_up, prereg/s1_selection.yaml `top_up`) reads the trials
so far (report/tables.py:outcomes, the same reading the tables use) and names the seeds still needed: at first the
first n seeds of prereg/seeds.txt, later the next unused seed for every trial that was not valid, up to
extra_seeds_max; an arm that cannot reach n is reported incomplete and gets no more jobs. Those seeds are cut into
blocks of the step's block size (10), each a run of consecutive seed lines, and per row the arms alternate block by
block (P, F, P, F ...), so jobs started in matrix order interleave the arms in time. Each block is one job on a fresh
runner (prereg/s1_selection.yaml: "each block a fresh runner install").

collect voids as `runner step` does: the trials one runner ran (the --seeds of their env stamp's command) form a block;
if more than void_fraction of its seeds have a harness error or no verdict, runner.void_block moves the block to
results/raw/void/, where its seeds stay used up and the top-up rule replaces them.
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import shutil
import sys

from matrix import runner
from matrix.seeds import top_up
from report import tables
from store import history

STEPS = {"cal": "CAL", "s1": "S1", "quick": "QUICK"}
TITLES = {"CAL": "Calibration", "S1": "Stage 1", "QUICK": "Quick check"}
QUICK = {"rows": ["2058"], "arms": ["P", "F"], "n": 2, "block": 2}  # one P and one F job, ~10 min each
QUICK_ROOT = os.path.join(runner.ROOT, "results", "quick")
TRIAL_FILES = tables.TRIAL_FILES


def load(step: str, seeds: int | None, prereg: str, run: str) -> dict:
    """The runner's cfg with the step's spec, plus `extra`: the top-up cap for the step."""
    cfg = runner.load_config(prereg, run)
    sel = tables._yaml(os.path.join(runner.ROOT, "prereg", "s1_selection.yaml"))
    if step == "QUICK":
        cfg["queue"]["QUICK"] = dict(QUICK)
    spec = cfg["queue"][step]
    extra = int(spec["n"]) if step == "QUICK" else int(sel["top_up"]["extra_seeds_max"][step])
    if seeds is not None:
        if not 1 <= seeds <= int(spec["block"]):
            raise SystemExit(f"--seeds must be 1..{spec['block']} (the block size), got {seeds}")
        cfg["queue"][step] = spec = {**spec, "n": seeds, "block": seeds}
        extra = seeds
    cfg["extra"] = extra
    return cfg


def arms_of(cfg: dict, gate: dict, step: str) -> tuple[list[tuple[str, str, str]], list[dict]]:
    """(row, arm, release) in the runner's order, and the rows the gate rules out (runner.plan does both)."""
    try:
        p = runner.plan(cfg, gate, step)
    except FileNotFoundError as e:  # S1 before prereg/s1.yaml is committed
        raise SystemExit(f"stage s1 needs {e.filename}: commit it after calibration (docs/reproduce.md)") from None
    return list(dict.fromkeys((b["row"], b["arm"], b["release"]) for b in p["blocks"])), p["not_runnable"]


def clauses(row: str) -> set[str]:
    gt = tables._yaml(os.path.join(runner.ROOT, "prereg", "ground_truth.yaml"))["rows"]
    return next((tables.clauses_of(r) for r in gt if r["row"] == f"#{row}"), set())


def arm_state(cfg: dict, step: str, root: str, row: str, arm: str, release: str) -> dict:
    seeds = runner.seeds_of(cfg)
    n = int(cfg["queue"][step]["n"])
    valid, hits = tables.outcomes(root, row, arm, release, clauses(row))
    try:
        t = top_up(seeds, n, cfg["extra"], valid)
    except ValueError as e:
        raise SystemExit(f"{history.trial_dir(os.path.join(root, 'results', 'raw'), row, arm, release)}: {e}") from None
    state = "complete" if t["complete"] else "incomplete" if t["exhausted"] else "running" if valid else "pending"
    return {"row": row, "arm": arm, "release": release, "n": n, "valid": t["valid"],
            "flagged": sum(hits.get(s, False) for s in t["counted"]), "clauses": sorted(clauses(row)),
            "not_valid": sum(not v for v in valid.values()), "extra_used": sum(seeds.index(s) >= n for s in valid),
            "extra_max": cfg["extra"], "next": t["next"], "reason": t["reason"], "state": state}


def runs(seeds: list[int], picked: list[int], size: int) -> list[tuple[int, int]]:
    """picked seeds as (first line, count) runs of consecutive seed lines, none longer than size."""
    out: list[tuple[int, int]] = []
    for line in sorted(seeds.index(s) for s in picked):
        if out and out[-1][0] + out[-1][1] == line and out[-1][1] < size:
            out[-1] = (out[-1][0], out[-1][1] + 1)
        else:
            out.append((line, 1))
    return out


def job_matrix(cfg: dict, step: str, arms: list[dict]) -> list[dict]:
    seeds, size = runner.seeds_of(cfg), int(cfg["queue"][step]["block"])
    jobs = []
    for row in dict.fromkeys(a["row"] for a in arms):
        per_arm = [[{"row": a["row"], "arm": a["arm"], "release": a["release"], "first": str(f), "seeds": str(k)}
                    for f, k in runs(seeds, a["next"], size)] for a in arms if a["row"] == row]
        for blk in itertools.chain.from_iterable(itertools.zip_longest(*per_arm)):  # P, F, P, F ... within the row
            if blk:
                jobs.append({"block": len(jobs), **blk})
    return jobs


# --- voiding -------------------------------------------------------------------------------------------------------
def ran_together(d: str) -> list[tuple[int, ...]]:
    """The blocks in one trial dir: the seeds each runner was told to run (`--seeds` of the env stamp's command).
    A trial without an env stamp joins the block that lists it, or is a block of its own."""
    stems = tables._stems(d)
    groups: set[tuple[int, ...]] = set()
    for seed in stems:
        env = runner.load_json(os.path.join(d, f"{seed}.env.json"), {}) or {}
        cmd = [str(x) for x in env.get("command") or []]
        if "--seeds" in cmd and cmd.index("--seeds") + 1 < len(cmd):
            groups.add(tuple(int(x) for x in cmd[cmd.index("--seeds") + 1].split(",")))
    listed = {s for g in groups for s in g}
    return sorted(groups) + [(s,) for s in sorted(stems) if s not in listed]


def void_due(cfg: dict, root: str, arms: list[tuple[str, str, str]]) -> list[dict]:
    raw, seeds, out = os.path.join(root, "results", "raw"), runner.seeds_of(cfg), []
    for row, arm, release in arms:
        d = history.trial_dir(raw, row, arm, release)
        present = set(tables._stems(d))
        valid, _ = tables.outcomes(root, row, arm, release)
        for group in ran_together(d):
            if not present & set(group):
                continue
            bad = sum(not valid.get(s, False) for s in group)  # harness error, or planned and never finished
            if bad / len(group) > float(cfg.get("void_fraction", 0.10)):
                line = seeds.index(group[0]) if group[0] in seeds else 0
                out.append({"row": row, "arm": arm, "release": release, "block": line, "seeds": list(group),
                            "not_valid": bad})
    return out


def void_pass(cfg: dict, root: str, arms) -> list[dict]:
    raw = os.path.join(root, "results", "raw")
    return [{**b, "moved_to": os.path.relpath(runner.void_block(b, raw), raw).replace(os.sep, "/")}
            for b in void_due(cfg, root, arms)]


# --- merge ---------------------------------------------------------------------------------------------------------
def raw_of(d: str) -> str | None:
    """A block artifact holds raw/ (its root is results/); a campaign artifact holds results/raw/, and for quick or
    smoke runs results/quick/results/raw/. A block whose job stopped before any trial uploads no raw/."""
    if not os.path.isdir(d):
        raise SystemExit(f"{d}: not a directory")
    for cand in (os.path.join(d, "results", "quick", "results", "raw"), os.path.join(d, "results", "raw"),
                 os.path.join(d, "raw")):
        if os.path.isdir(cand):
            return cand
    print(f"{d}: no raw/ inside, nothing to merge", file=sys.stderr)
    return None


def merge(src: str, raw: str) -> int:
    """Copy src's trial files into raw. Never overwrites: a file already there must be identical. hashes.json files
    (runner.check_hash) are unioned, and a seed whose schedule hash differs is refused. A history with no verdict
    beside it is an attempt whose job stopped mid-trial: it holds no result and the plan runs that seed again, so its
    files are not merged (merged, finalize would gzip it over the finished rerun's history)."""
    copied = unfinished = 0
    for dirpath, _, files in os.walk(src):
        rel = os.path.relpath(dirpath, src)
        seeds = {f[: -len(s)] for f in files for s in (history.GZ, history.PLAIN) if f.endswith(s)}
        skip = {n for n in seeds if n + ".verdict.json" not in files}
        unfinished += len(skip)
        for f in files:
            if rel == "." and f.endswith("-campaign.json"):
                continue  # regenerated by collect
            if f.split(".", 1)[0] in skip:
                continue
            if f.endswith((history.GZ, history.PLAIN)):
                other = history.stem(f) + (history.PLAIN if f.endswith(history.GZ) else history.GZ)
                if os.path.exists(os.path.join(raw, rel, other)):
                    raise SystemExit(f"{os.path.join(raw, rel, other)} holds this seed already: refusing {f} beside it")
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
    if unfinished:
        print(f"{src}: {unfinished} unfinished histories (no verdict) not merged", file=sys.stderr)
    return copied


# --- report --------------------------------------------------------------------------------------------------------
def status(cfg: dict, step: str, root: str, gate: dict) -> dict:
    keys, not_runnable = arms_of(cfg, gate, step)
    arms = [arm_state(cfg, step, root, *k) for k in keys]
    totals = {s: sum(a["state"] == s for a in arms) for s in ("complete", "running", "pending", "incomplete")}
    return {"step": step, "arms": arms, "totals": totals, "not_runnable": not_runnable,
            "void_due": void_due(cfg, root, keys)}


def markdown(st: dict) -> str:
    """The step summary: plain sentences first, then one table row per arm."""
    t, arms = st["totals"], st["arms"]
    out = [f"## {TITLES.get(st['step'], st['step'])}", "",
           f"{t['complete']} of {len(arms)} arms have all their valid trials, {t['running'] + t['pending']} still "
           f"need trials, {t['incomplete']} could not reach their count within the extra seeds allowed.", ""]
    for a in arms:
        what = f"{a['flagged']} flagged by {', '.join(a['clauses']) or 'its clause'}" if a["valid"] else "none yet"
        line = f"- Row #{a['row']}, arm {a['arm']} (virtax {a['release']}): {a['valid']} of {a['n']} valid trials, {what}"
        if a["not_valid"]:
            line += f"; {a['not_valid']} trials not valid (harness error or voided block), replaced by the next seeds"
        if a["state"] == "incomplete":
            line += f"; {a['reason']}"
        elif a["next"]:
            line += f"; {len(a['next'])} seeds to run next"
        out.append(line + ".")
    for r in st["not_runnable"]:
        out.append(f"- Row #{r['row']} not run: release {', '.join(r['not_usable'])} did not pass the install gate.")
    if st["void_due"]:
        out.append(f"- {len(st['void_due'])} blocks are over the harness-error limit and not yet voided.")
    out += ["", "| row | arm | release | valid | flagged | not valid | extra seeds used | next | state |",
            "|---|---|---|---:|---:|---:|---:|---:|---|"]
    for a in arms:
        out.append(f"| #{a['row']} | {a['arm']} | {a['release']} | {a['valid']}/{a['n']} | {a['flagged']} | "
                   f"{a['not_valid']} | {a['extra_used']}/{a['extra_max']} | {len(a['next'])} | {a['state']} |")
    return "\n".join(out) + "\n"


def select(root: str, out: str | None = None) -> str:
    """Apply the preregistered S1 rule (prereg/s1_selection.yaml) to finished calibration and write prereg/s1.yaml.
    Refuses while calibration is unfinished, and never rewrites an s1.yaml already committed."""
    out = out or os.path.join(runner.ROOT, "prereg", "s1.yaml")
    if os.path.exists(out):
        raise SystemExit(f"{out} exists: S1 rows are committed once, before the first S1 trial")
    gt = {r["row"]: r for r in tables._yaml(os.path.join(runner.ROOT, "prereg", "ground_truth.yaml"))["rows"]}
    arms, done = tables.calibration_arms(root, gt)
    if not done:
        raise SystemExit("calibration is not finished: run it (stage cal) and collect, then select")
    rows = tables.select_s1({c: (a["x"], a["n"]) for c, a in arms.items()})
    if not rows:
        raise SystemExit("no candidate has a calibration hit: m = 0, there is no S1 to run")
    n = int(runner.load_yaml(os.path.join(runner.ROOT, "matrix", "run.yaml"))["queue"]["S1"]["n"])
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("# Written by `python -m matrix.plan select cal` from the calibration counts in results/tables/calibration.md,\n"
                "# by the rule in prereg/s1_selection.yaml. Commit before the first S1 trial.\n"
                f"rows: [{', '.join(repr(r) for r in rows)}]\nn: {n}\n")
    return f"wrote {out}: rows {rows}, m = {len(rows)}, n = {n} per arm"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("plan", "status", "collect", "select"))
    ap.add_argument("stage", choices=sorted(STEPS))
    ap.add_argument("dirs", nargs="*", help="collect: downloaded artifact directories")
    ap.add_argument("--seeds", type=int, help="smoke run: only the first K seeds per arm, under results/quick/")
    ap.add_argument("--prereg", default=os.path.join(runner.ROOT, "prereg", "prereg.yaml"))
    ap.add_argument("--run", default=os.path.join(runner.ROOT, "matrix", "run.yaml"))
    ap.add_argument("--gate", default=os.path.join(runner.ROOT, "results", "gate", "gate.json"))
    ap.add_argument("--root", help="tree holding results/raw (default: the repo; results/quick for quick or --seeds)")
    ap.add_argument("--github-output", help="plan: append matrix= and count= to this file")
    a = ap.parse_args(argv)
    if a.dirs and a.cmd != "collect":
        ap.error("directories are only for collect")
    step = STEPS[a.stage]
    root = a.root or (QUICK_ROOT if step == "QUICK" or a.seeds is not None else runner.ROOT)
    cfg = load(step, a.seeds, a.prereg, a.run)
    gate = runner.load_json(a.gate)
    if gate is None:
        raise SystemExit(f"{a.gate} is missing: run the gate workflow (gate.yml) and commit results/gate/gate.json")
    raw = os.path.join(root, "results", "raw")
    if a.cmd == "collect":
        copied = sum(merge(src, raw) for src in map(raw_of, a.dirs) if src)
        voided = void_pass(cfg, root, arms_of(cfg, gate, step)[0])
        st = status(cfg, step, root, gate)
        st.update(seeds_override=a.seeds, voided_now=voided)
        runner.dump_json(os.path.join(raw, f"{step}-campaign.json"), st)
        print(f"merged {copied} files from {len(a.dirs)} artifacts into {raw}; voided {len(voided)} blocks",
              file=sys.stderr)
        print(markdown(st))
        return 0
    if a.cmd == "select":
        print(select(root), file=sys.stderr)
        return 0
    st = status(cfg, step, root, gate)
    if a.cmd == "status":
        print(markdown(st))
        return 0
    if st["void_due"]:
        raise SystemExit(f"{len(st['void_due'])} blocks exceed void_fraction but are not voided yet: "
                         "run scripts/collect.sh first")
    jobs = job_matrix(cfg, step, st["arms"])
    if len(jobs) > 256:
        raise SystemExit(f"{len(jobs)} blocks exceed GitHub's 256 jobs per matrix: dispatch again after this run")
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
