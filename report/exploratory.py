"""The exploratory rows of prereg/exploratory.yaml, judged by their exploratory clause (I6d, I6e, I6f).

    python -m report.exploratory            writes results/tables/exploratory.md
    python -m report.exploratory --check    exits 1 if the committed file differs

Verdicts are read from results/exploratory/ (the layout of results/raw/, filled from trial.yml artifacts); a verdict's
`exploratory` field holds what checker.check_exploratory found, its `violations` what the Stage 1 clauses found. A row
with P and F: every valid trial of its P release (arms P or CAL) against every valid trial of its F release (arm F),
one-sided Fisher. A promise row (no P or F): every valid trial, any arm and release, with the one-sided 95%
Clopper-Pearson bound on the rate. Not preregistered and never counted in Stage 1: the clauses and tau_frozen were
written after Stage 1 (prereg/CHANGELOG.md).
"""
import argparse
import glob
import json
import os
import sys

from report import tables as T
from stats.fisher import fisher_greater
from stats.intervals import clopper_pearson
from stats.permutation import block_perm_p, min_p
from matrix.seeds import read_seeds
from store.history import trial_dir

ROOT = T.ROOT
OUT = os.path.join(ROOT, "results", "tables", "exploratory.md")


BLOCK = 10


def arm(root, row, arm_, release, clause, n=None, blocks=None):
    """(valid, hits of the row's clause, exploratory or Stage 1, Stage 1 clauses that fired) over one trial directory; with n,
    only the trials of the first n seed lines (the row's committed window), and per-block [hit] lists added to
    `blocks` (block = seed line // 10)."""
    d = trial_dir(os.path.join(root, "results", "exploratory"), row, arm_, release)
    line = {sd: i for i, sd in enumerate(read_seeds(os.path.join(root, "prereg", "seeds.txt")))} if n else {}
    valid = hits = 0
    s1 = set()
    for f in sorted(glob.glob(os.path.join(d, "*.verdict.json"))):
        seed = int(os.path.basename(f).split(".")[0])
        if n and line.get(seed, n) >= n:
            continue
        with open(f, encoding="utf-8") as fh:
            v = json.load(fh)
        if v.get("harness_error"):
            continue
        valid += 1
        x = v.get("exploratory")
        xs = (x.get("violations") if isinstance(x, dict) else x) or []
        # the row's clause may be an exploratory one (in `exploratory`) or a Stage 1 one (#1992, #2099: I6a)
        hit = any(a.get("clause") == clause for a in xs + (v.get("violations") or []))
        hits += hit
        if blocks is not None:
            blocks.setdefault(line[seed] // BLOCK, []).append(hit)
        s1 |= {a["clause"] for a in v.get("violations") or []}
    return valid, hits, s1


# How docs/walk.md sorted the walk's hits, read from each history: I5 is a virtax behaviour against its promise, I6c a
# harness fault; every other clause that fired there is a checker false alarm.
WALK_NOT_FALSE_ALARM = {"I5": "a virtax finding", "I6c": "a harness fault"}


# rows with no clause of their own (kind walk or probe), named in the table's line
WHAT = {"walk": "blind walk", "walkf": "blind walk with storage faults",  # docs/walk.md, docs/walkf.md
        "storehang": "ops asked around storage restarts",  # docs/storehang.md
        "storehang2": "ops asked around storage restarts, the other two cells"}  # docs/storehang2.md


def walk_row(root, r):
    """A row with no clause of its own (the blind walks, docs/walk.md; storehang): every clause that fired, per trial."""
    n, tot, fired, false_alarm = r.get("n_per_arm"), 0, {}, 0
    line = {sd: i for i, sd in enumerate(read_seeds(os.path.join(root, "prereg", "seeds.txt")))}
    d = trial_dir(os.path.join(root, "results", "exploratory"), r["row"], r["arm"], r["release"])
    for f in sorted(glob.glob(os.path.join(d, "*.verdict.json"))):
        if n and line.get(int(os.path.basename(f).split(".")[0]), n) >= n:
            continue
        with open(f, encoding="utf-8") as fh:
            v = json.load(fh)
        if v.get("harness_error"):
            continue
        tot += 1
        x = v.get("exploratory")
        cs = {a["clause"] for a in (v.get("violations") or []) + ((x.get("violations") if isinstance(x, dict) else x) or [])}
        for c in cs:
            fired[c] = fired.get(c, 0) + 1
        false_alarm += bool(cs - set(WALK_NOT_FALSE_ALARM))
    what = WHAT[r["row"]]
    if not tot:
        return f"| {r['row']} | any | {what} on {r['release']}: not run | - | - | - | - |"
    per = ", ".join(f"`{c}` {k}/{tot}" for c, k in sorted(fired.items())) or "none"
    why = ", ".join(f"`{c}` {k}" for c, k in WALK_NOT_FALSE_ALARM.items() if c in fired)
    if r["row"] != "walk":  # its hits are sorted by cause in its own prediction doc, not by walk.md's sort
        note = f". Prediction and reading: [{os.path.basename(r['prediction'])}](../../{r['prediction']})"
    else:
        note = (f". Sorted by cause in [walk.md](../../docs/walk.md): checker false alarms in {false_alarm} of {tot} trials"
                + (f"; {why}" if why else "")) if fired else ""
    return (f"| {r['row']} | any | {what} on {r['release']}: {tot} valid trials; clauses that fired: {per}{note} "
            "| - | - | - | - |")


def build(root: str = ROOT) -> str:
    rows = (T._yaml(os.path.join(root, "prereg", "exploratory.yaml")) or {}).get("rows", [])
    lines = ["# Exploratory rows", "",
             "Rows of [prereg/exploratory.yaml](../../prereg/exploratory.yaml), judged by their exploratory clause "
             "(`checker.check_exploratory`). Not preregistered, never counted in Stage 1: the clauses and `tau_frozen` "
             "were written after Stage 1 ([prereg/CHANGELOG.md](../../prereg/CHANGELOG.md)). A row with a bug: its P "
             "release against its F release, one-sided Fisher. A documented promise with no known bug: the rate, with "
             "a one-sided 95% Clopper-Pearson bound. A row with a committed `n_per_arm` counts only its first n seed "
             "lines, in blocks of 10 (one runner install each); the block-level p (exact permutation with blocks as "
             "units, as in [blocks.md](blocks.md)) does not assume independent trials, the trial-level p does. "
             "Generated by `python -m report.exploratory` from `results/exploratory/`.", "",
             "| row | clause | bug release: flagged / valid (per block) | fixed release: flagged / valid (per block) | trial-level p | block-level p (smallest possible) | Stage 1 clauses that fired |",
             "|---|---|---|---|---|---|---|"]
    for r in rows:
        row, cl = r["row"], r["clause"]
        if r.get("kind") in ("walk", "probe"):
            lines.append(walk_row(root, r))
            continue
        if r.get("P") and r.get("F"):
            n = r.get("n_per_arm")
            vp = hp = 0
            s1, bp, bf = set(), {}, {}
            for a in ("P", "CAL"):
                v, h, s = arm(root, row, a, r["P"], cl, n, bp)
                vp, hp, s1 = vp + v, hp + h, s1 | s
            vf, hf, s = arm(root, row, "F", r["F"], cl, n, bf)
            s1 |= s
            if not (vp or vf):
                lines.append(f"| {row} | `{cl}` | {r['P']}: not run | {r['F']}: not run | - | - | - |")
                continue
            p = f"{fisher_greater(hp, vp, hf, vf):.2g}" if vp and vf else "-"
            per = lambda b: (" (" + ", ".join(f"{sum(x)}/{len(x)}" for _, x in sorted(b.items())) + ")") if b else ""  # noqa: E731
            share = lambda b: [sum(x) / len(x) for _, x in sorted(b.items())]  # noqa: E731
            bpv = (f"{block_perm_p(share(bp), share(bf)):.2g} ({min_p(len(bp), len(bf)):.2g})" if bp and bf else "-")
            lines.append(f"| {row} | `{cl}` | {r['P']}: {hp}/{vp}{per(bp)} | {r['F']}: {hf}/{vf}{per(bf)} | {p} | {bpv} | "
                         f"{', '.join(sorted(s1)) or 'none'} |")
        else:
            tot = hit = 0
            s1, rels = set(), set()
            base = os.path.join(root, "results", "exploratory", row.lstrip("#"))
            for d in sorted(glob.glob(os.path.join(base, "*", "*"))):
                a, rel = os.path.basename(os.path.dirname(d)), os.path.basename(d)
                v, h, s = arm(root, row, a, rel, cl)
                if v:
                    rels.add(rel)
                tot, hit, s1 = tot + v, hit + h, s1 | s
            if not tot:
                lines.append(f"| {row} | `{cl}` | promise, no bug: not run | - | - | - | - |")
                continue
            ub = clopper_pearson(hit, tot, 0.90)[1]
            lines.append(f"| {row} | `{cl}` | promise, no bug: {hit}/{tot} on {', '.join(sorted(rels))} (rate at most {ub:.3f}) "
                         f"| - | - | - | {', '.join(sorted(s1)) or 'none'} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    text = build()
    if a.check:
        have = open(a.out, encoding="utf-8").read() if os.path.exists(a.out) else None
        if have != text:
            print(f"{a.out} differs from what results/exploratory/ regenerates", file=sys.stderr)
            return 1
        return 0
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
