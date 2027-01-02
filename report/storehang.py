"""Ops left hanging by a storage restart (rows storehang and storehang2, docs/storehang.md and docs/storehang2.md)
against the predictions committed before they ran.

    python -m report.storehang       writes results/tables/storehang.md and results/tables/storehang2.md

Over the valid trials (no harness_error) of seed lines 0-29 (each row's committed n_per_arm), arm CAL on 0.1.29, read
from each trial's history: whether each probe's op timed out (driver status error:timeout, no answer within B), and
how long after its restart it was asked. Then each row's prediction, part by part, and, not predicted, the block-level
p of its Fisher pair (exact permutation with the blocks of 10 as units, as report/exploratory.py gives it). The
histories are not in git, so report/report.sh skips these tables.
"""
import argparse
import glob
import json
import os
import sys

from matrix.seeds import read_seeds
from report import tables as T
from stats.fisher import fisher_greater
from stats.permutation import block_perm_p, min_p
from store.history import fix_lineage, history_path, read_history, stored, trial_dir

ROOT = T.ROOT
ARM, RELEASE, LINES, BLOCK = "CAL", "0.1.29", range(0, 30), 10
# per row: its probes, each (its op's op_id, the op_id its restart is keyed to, what it is), from the row's workload
# (driver/workloads/rstorehang.py, rstorehang2.py); the prediction in the row's doc, written before any of its trials
# ("min"/"max": a probe's timeouts at least/at most k; "fisher": one-sided Fisher of the first probe over the second)
ROWS = {
    "storehang": {
        "title": "Ops left hanging by a storage restart",
        "setup": "three machines a trial",
        "probes": {"E": ("o8", "o8", "hibernate E, paused since before a restart, ~1 s after it"),
                   "L": ("o4", "o2", "hibernate L, running at a restart, paused ~35 s and asked ~40 s after it"),
                   "Pz": ("o6", "o5", "capture Pz, paused since before a restart, ~15 s after it")},
        "predicted": [("min", "E", 13), ("max", "L", 1), ("fisher", "E", "L", 0.05), ("min", "Pz", 13)],
    },
    "storehang2": {
        "title": "Ops left hanging by a storage restart: the other two cells",
        "setup": "two machines a trial",
        "probes": {"R1": ("o2", "o2", "hibernate R1, running at a restart, ~1 s after it"),
                   "P40": ("o4", "o3", "hibernate P40, paused since before a restart, ~40 s after it")},
        "predicted": [("min", "P40", 13), ("max", "R1", 5), ("fisher", "P40", "R1", 0.05)],
    },
}


def out_path(row, root=ROOT):
    return os.path.join(root, "results", "tables", f"{row}.md")


def probes(records, row="storehang"):
    """{probe: (timed out, s from its restart's t_send to the op's t_req, or None)} for one history."""
    ops = {r["op_id"]: r for r in records if r.get("src") == "driver"}
    sent = {(r.get("trigger") or {}).get("op_id"): r["t_send"] for r in records
            if r.get("src") == "nemesis" and r.get("fault") == "restart"}
    out = {}
    for name, (op_id, key, _) in ROWS[row]["probes"].items():
        o = ops.get(op_id)
        asked = o is not None and o["status"] != "not_sent"  # an op never asked counts as not timed out
        out[name] = (asked and o["status"] == "error:timeout",
                     o["t_req"] - sent[key] if asked and key in sent else None)
    return out


def judge(root, row="storehang"):
    """(valid trials, valid trials with a local history, {probe: [(timed out, gap, block)]})."""
    line = {sd: i for i, sd in enumerate(read_seeds(os.path.join(root, "prereg", "seeds.txt")))}
    base = os.path.join(root, "results", "exploratory")
    valid, judged, per = 0, 0, {p: [] for p in ROWS[row]["probes"]}
    for vf in sorted(glob.glob(os.path.join(trial_dir(base, row, ARM, RELEASE), "*.verdict.json"))):
        seed = int(os.path.basename(vf).split(".")[0])
        if line.get(seed) not in LINES:
            continue
        with open(vf, encoding="utf-8") as f:
            if json.load(f).get("harness_error"):
                continue
        valid += 1
        h = stored(history_path(base, row, ARM, RELEASE, seed))
        if h is None:
            continue
        judged += 1
        for p, v in probes(fix_lineage(read_history(h)), row).items():
            per[p].append(v + (line[seed] // BLOCK,))
    return valid, judged, per


def _gaps(vs):
    g = [x for _, x, _ in vs if x is not None]
    return f"{min(g):.2f} to {max(g):.2f} s" if g else "-"


def _shares(vs):
    """Each block's timed-out share, in block order."""
    blocks = {}
    for t, _, b in vs:
        blocks.setdefault(b, []).append(t)
    return [sum(x) / len(x) for _, x in sorted(blocks.items())]


def build(root=ROOT, row="storehang"):
    spec = ROWS[row]
    lines = [f"# {spec['title']}", "",
             f"Row `{row}` ([docs/{row}.md](../../docs/{row}.md)): {spec['setup']}, each with a "
             "restart of virtax-storage of its own, seed lines 0-29 of prereg/seeds.txt, arm CAL on 0.1.29. An op "
             "times out when the driver has no answer within B (status `error:timeout`). Not preregistered and never a "
             "Stage 1 result. Generated by `python -m report.storehang` from the verdicts and the histories, which are "
             "not in git.", ""]
    valid, n, per = judge(root, row)
    if not valid:
        return "\n".join(lines + ["Not run."]) + "\n"
    if not n:
        return "\n".join(lines + [f"{valid} valid trials; no history is local: not judged."]) + "\n"
    out = {p: sum(t for t, _, _ in vs) for p, vs in per.items()}
    lines += [f"{n} valid trials judged from their histories" + (f" ({valid - n} more valid, no local history)"
                                                                 if valid > n else "") + ".", "",
              "| probe | op | asked after its restart | timed out / valid |", "|---|---|---|---|"]
    lines += [f"| {p} | {what} | {_gaps(per[p])} | {out[p]}/{n} |" for p, (_, _, what) in spec["probes"].items()]
    held = lambda ok: "held" if ok else "failed"  # noqa: E731
    parts, first = [], True
    for kind, *a in spec["predicted"]:
        if kind == "fisher":
            hi, lo, below = a
            p = fisher_greater(out[hi], n, out[lo], n)
            parts.append((p < below, f"one-sided Fisher {hi} against {lo} p = {p:.2g} (predicted: below {below})"))
            pair = (hi, lo)
            continue
        probe, k = a
        ok = out[probe] >= k if kind == "min" else out[probe] <= k
        parts.append((ok, f"{probe} {'timed out in' if first else 'in'} {out[probe]} "
                          f"(predicted: at {'least' if kind == 'min' else 'most'} {k})"))
        first = False
    lines += ["", "; ".join(f"{t}: {held(ok)}" for ok, t in parts) + ".",
              "", f"The prediction {held(all(ok for ok, _ in parts))}."]
    hi, lo = pair
    bh, bl = _shares(per[hi]), _shares(per[lo])
    lines += ["", f"Not predicted: the block-level p of {hi} against {lo}, exact permutation with the blocks of 10 as "
                  f"units: {block_perm_p(bh, bl):.2g} (smallest possible with {len(bh)} and {len(bl)} blocks: "
                  f"{min_p(len(bh), len(bl)):.2g}). The trial-level Fisher p treats the {hi} and {lo} of one trial, "
                  "and the trials of one block, as independent draws; the block-level p assumes neither, and with "
                  "three blocks a probe it cannot go below 0.05."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args(argv)
    for row in ROWS:
        text = build(a.root, row)
        with open(out_path(row, a.root), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
