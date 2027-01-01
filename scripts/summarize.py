#!/usr/bin/env python3
"""Record counts of trial histories: python3 scripts/summarize.py [results/raw] [--out FILE.json]

For each <row>/<arm>/<release>/<seed>.jsonl: records per src, probe records per kind and per machine, probe records
with no machine (the host service's WhoIs found none), and the verdict (harness_error, violations by clause).
Prints a table and writes the same as JSON. Exit 1 when there is no history at all; with --strict, also when a
trial has a harness error, no verdict, or no probe record tagged with a machine.
"""

from __future__ import annotations

import collections
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from store.history import read_history  # noqa: E402


def one(path: str) -> dict:
    recs = read_history(path)
    probe = [r for r in recs if r.get("src") == "probe"]
    out = {
        "history": os.path.relpath(path, ROOT).replace(os.sep, "/"),
        "records": len(recs),
        "by_src": dict(collections.Counter(r.get("src") for r in recs)),
        "probe_by_kind": dict(collections.Counter(r.get("kind") for r in probe)),
        "probe_by_machine": dict(collections.Counter(str(r.get("machine")) for r in probe)),
        "probe_untagged": sum(1 for r in probe if not r.get("machine")),
        "driver_ops": [f"{r.get('op')}:{r.get('status')}" for r in recs if r.get("src") == "driver"],
    }
    verdict = path[: -len(".jsonl")] + ".verdict.json"
    if os.path.exists(verdict):
        with open(verdict, encoding="utf-8") as f:
            v = json.load(f)
        out["harness_error"] = v.get("harness_error")
        out["violations"] = dict(collections.Counter(x.get("clause") for x in v.get("violations") or []))
    else:
        out["verdict"] = "missing"
    return out


def main(argv: list[str]) -> int:
    out_path = None
    strict = "--strict" in argv
    argv = [x for x in argv if x != "--strict"]
    if "--out" in argv:
        i = argv.index("--out")
        out_path = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    raw = argv[0] if argv else os.path.join(ROOT, "results", "raw")
    paths = sorted(p for p in glob.glob(os.path.join(raw, "**", "*.jsonl"), recursive=True)
                   if os.sep + "void" + os.sep not in p)
    rows = [one(p) for p in paths]
    for r in rows:
        print(f"{r['history']}: {r['records']} records {r['by_src']}")
        print(f"  probe kinds {r['probe_by_kind']} machines {r['probe_by_machine']} untagged {r['probe_untagged']}")
        print(f"  driver {' '.join(r['driver_ops'])}")
        print(f"  harness_error {bool(r.get('harness_error'))} violations {r.get('violations', r.get('verdict'))}")
        if r.get("harness_error"):
            print("  " + r["harness_error"].replace("\n", "\n  "))
    if out_path:
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2)
    if not rows:
        return 1
    bad = [r["history"] for r in rows if r.get("harness_error") or "violations" not in r
           or sum(n for m, n in r["probe_by_machine"].items() if m != "None") == 0]
    if strict and bad:
        print(f"{len(bad)} of {len(rows)} trials have a harness error, no verdict or no tagged probe record: {bad}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
