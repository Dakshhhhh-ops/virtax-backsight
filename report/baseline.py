"""The API baseline: what a user would have seen from virtax's own answers, next to what Backsight saw.

For every valid trial of every calibration and S1 arm, it reads the history and asks two questions:
  API    did any op the driver asked get an answer other than ok (an error, a timeout, or an op not sent because an
         earlier one failed)? This is the oracle a harness without a guest probe has: the API's own word.
  ours   did the row's own clause fire (the committed verdict, as the tables count it)?
A bug Backsight flags while every API answer was ok is a silent bug: nothing but the guest's view shows it.

    python -m report.baseline            writes results/tables/baseline.md
    python -m report.baseline --check    exits 1 if the committed file differs

It needs the histories, which git does not hold: download the release assets first (docs/reproduce.md), or run it
where the campaign was collected. It refuses to write while any counted trial's history is missing.
"""
import argparse
import json
import os
import sys

from report import tables as T
from store import history

ROOT = T.ROOT


def api_error(path: str) -> bool:
    return any(r.get("src") == "driver" and r.get("status") != "ok" for r in history.iter_history(path))


def arm_rows(root: str) -> list[tuple[str, str, str, str]]:
    """(row, arm, release, step) for every calibration candidate and, once committed, every S1 row's P and F."""
    gt = {r["row"]: r for r in T._yaml(os.path.join(root, "prereg", "ground_truth.yaml"))["rows"]}
    out = [(c, "CAL", gt[c]["P"], "CAL") for c in T.CANDIDATES]
    s1 = T._yaml(os.path.join(root, "prereg", "s1.yaml"))
    for row in (s1 or {}).get("rows", []):
        out += [(row, "P", gt[row]["P"], "S1"), (row, "F", gt[row]["F"], "S1")]
    return out, gt


def count(root: str, row: str, arm: str, release: str, clauses: set) -> dict:
    """Valid trials of the arm with their API and Backsight outcomes; histories missing for valid trials."""
    d = history.trial_dir(os.path.join(root, "results", "raw"), row, arm, release)
    c = {"n": 0, "api": 0, "ours": 0, "silent": 0, "missing": []}
    for seed, vp in sorted(T._stems(d).items()):
        if vp is None:
            continue
        with open(vp, encoding="utf-8") as f:
            void, hit = T.verdict(json.load(f), clauses)
        if void:
            continue
        h = os.path.join(d, f"{seed}.jsonl")
        if history.stored(h) is None:
            c["missing"].append(h)
            continue
        api = api_error(h)
        c["n"] += 1
        c["api"] += api
        c["ours"] += hit
        c["silent"] += hit and not api
    return c


def exploratory_rows(root: str) -> list[str]:
    """The same two questions for the exploratory bug rows (prereg/exploratory.yaml), over each arm's committed window
    (its first n_per_arm seed lines); hits as report.exploratory counts them (the row's clause, exploratory or Stage 1)."""
    import glob
    x = T._yaml(os.path.join(root, "prereg", "exploratory.yaml"))
    from matrix.seeds import read_seeds
    line = {sd: i for i, sd in enumerate(read_seeds(os.path.join(root, "prereg", "seeds.txt")))}
    out, missing = [], []
    for r in x["rows"]:
        if not r.get("P") or not r.get("clause"):
            continue
        row, n = r["row"].lstrip("#"), r.get("n_per_arm")
        for arm, rel in (("P", r["P"]), ("CAL", r["P"]), ("F", r["F"])):
            d = history.trial_dir(os.path.join(root, "results", "exploratory"), row, arm, rel)
            c = {"n": 0, "api": 0, "ours": 0, "silent": 0}
            for vp in sorted(glob.glob(os.path.join(d, "*.verdict.json"))):
                seed = int(os.path.basename(vp).split(".")[0])
                if n and line.get(seed, n) >= n:
                    continue
                with open(vp, encoding="utf-8") as f:
                    v = json.load(f)
                if v.get("harness_error"):
                    continue
                h = os.path.join(d, f"{seed}.jsonl")
                if history.stored(h) is None:
                    missing.append(h)
                    continue
                xv = v.get("exploratory")
                xs = (xv.get("violations") if isinstance(xv, dict) else xv) or []
                hit = any(a.get("clause") == r["clause"] for a in xs + (v.get("violations") or []))
                api = api_error(h)
                c["n"] += 1
                c["api"] += api
                c["ours"] += hit
                c["silent"] += hit and not api
            if c["n"]:
                out.append(f"| {r['row']} | {r['clause']} | {arm} | {rel} | {c['n']} | {c['api']} | {c['ours']} | "
                           f"{c['silent']} |")
    if missing:
        raise SystemExit(f"{len(missing)} valid exploratory trials have no history here (first: {missing[0]}); "
                         "download release `exploratory` first")
    return out


def build(root: str = ROOT) -> str:
    arms, gt = arm_rows(root)
    lines = ["# API baseline: virtax's own answers vs Backsight", "",
             "Per valid trial: did any op get an answer other than ok from the virtax API (error, timeout, or not sent "
             "after an earlier failure), and did Backsight flag the row's own clause. \"Silent\": flagged while every "
             "API answer was ok. Generated by `python -m report.baseline` from the histories.", "",
             "| row | bug's clause | arm | release | valid trials | API reported an error | Backsight flagged the bug | "
             "silent (API all ok) |", "|---|---|---|---|---|---|---|---|"]
    missing, flagged, silent, bugs, silent_bugs = [], 0, 0, set(), set()
    per_row, fires_on_fix = {}, set()  # a row whose fixed release fires too is not evidence the API misses *that bug*
    for row, arm, rel, _ in arms:
        c = count(root, row, arm, rel, T.clauses_of(gt[row]))
        missing += c["missing"]
        if arm == "F" and c["ours"]:
            fires_on_fix.add(row)
        if arm != "F":  # the arms that have the bug
            flagged, silent = flagged + c["ours"], silent + c["silent"]
            f0, s0 = per_row.get(row, (0, 0))
            per_row[row] = (f0 + c["ours"], s0 + c["silent"])
        if c["n"]:
            lines.append(f"| {row} | {gt[row]['clause']} | {arm} | {rel} | {c['n']} | {c['api']} | {c['ours']} | "
                         f"{c['silent']} |")
    # per bug, over all its arms that have the bug (calibration and Stage 1 P together), not per arm
    bugs = {r for r, (f, _) in per_row.items() if f}
    silent_bugs = {r for r, (f, s_) in per_row.items() if f and s_ == f}
    if missing:
        raise SystemExit(f"{len(missing)} valid trials have no history here (first: {missing[0]}); "
                         "download the campaign release assets first")
    lines += ["", f"On the releases that have the bug: {flagged} trials flagged, {silent} of them while every API answer "
              f"was ok; for {len(silent_bugs)} of the {len(bugs)} bugs flagged, every flagged trial was silent."]
    if fires_on_fix:
        kf = sum(per_row[r][0] for r in per_row if r not in fires_on_fix)
        ks = sum(per_row[r][1] for r in per_row if r not in fires_on_fix)
        lines[-1] += (f" Without {', '.join(sorted(fires_on_fix))}, whose fixed release fires too: {ks} of {kf} flagged "
                      "trials silent.")
    ex = exploratory_rows(root)
    if ex:
        lines += ["", "## Exploratory rows", "", "The same count for the rows of prereg/exploratory.yaml (never counted in "
                  "Stage 1), over each arm's committed seed lines.", "",
                  "| row | row's clause | arm | release | valid trials | API reported an error | Backsight flagged the "
                  "bug | silent (API all ok) |", "|---|---|---|---|---|---|---|---|"] + ex
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    text = build(a.root)
    out = os.path.join(a.root, "results", "tables", "baseline.md")
    if a.check:
        same = os.path.exists(out) and open(out, encoding="utf-8").read() == text
        print("baseline.md matches the histories" if same else "baseline.md differs from the histories", file=sys.stderr)
        return 0 if same else 1
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"wrote {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
