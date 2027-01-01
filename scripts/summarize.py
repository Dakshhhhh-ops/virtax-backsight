#!/usr/bin/env python3
"""Record counts of trial histories:
    python3 scripts/summarize.py [results/raw] [--out FILE.json] [--strict] [--markdown FILE]
        [--probe-check results/trial/probe-check.json] [--run-url URL]

For each <row>/<arm>/<release>/<seed>.jsonl: records per src, probe records per kind and per machine, probe records
with no machine (the host service's WhoIs found none), and the verdict (harness_error, violations by clause).
Prints a table and writes the same as JSON; --markdown appends a plain-words report (the trial workflow points it
at $GITHUB_STEP_SUMMARY). Exit 1 when there is no history at all; with --strict, also when a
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


SRCS = ("driver", "event", "moving", "nemesis", "probe", "harness")


def problems(r: dict) -> list[str]:
    out = []
    if r.get("harness_error"):
        last = r["harness_error"].strip().splitlines()[-1]
        out.append(f"harness error: `{last[:200]}`")
    if "violations" not in r:
        out.append("no verdict file")
    if sum(n for m, n in r["probe_by_machine"].items() if m != "None") == 0:
        out.append("no probe record from inside a machine")
    return out


def markdown(rows: list[dict], check: dict | None, run_url: str | None) -> str:
    md = ["## Backsight trial", ""]
    if check is not None:
        if check.get("ok"):
            steps = check.get("steps", {})
            md.append(f"**Probe path check passed.** {check.get('probe_records', 0)} records from inside the guest reached "
                      f"the recorder through the host service ({check.get('untagged_probe_records', 0)} without a "
                      f"machine id). Fork copy: {steps.get('fork', {}).get('kinds', {})}.")
            reads = check.get("disk_reads") or []
            if reads:
                md.append(f"Disk log: {check.get('disk_flushed', 0)} flushed writes; readbacks "
                          + ", ".join(f"prefix {d['prefix_end']} {'valid' if d['valid'] else 'INVALID'}" for d in reads) + ".")
            md.append(f"Checker on these records: {check.get('checker') or 'no violations'}.")
        else:
            md.append(f"**Probe path check failed:** {check.get('error') or check.get('checker')}")
        md.append("")
    if not rows:
        md.append("**No trial history was written.** See the Trials step's log.")
    else:
        ok = sum(1 for r in rows if not problems(r))
        md.append(f"**{ok} of {len(rows)} trials ran cleanly** (verdict written, probe records present, no harness error).")
        md += ["", "| history | " + " | ".join(SRCS) + " | violations | problems |",
               "|---|" + "---|" * len(SRCS) + "---|---|"]
        for r in rows:
            name = r["history"].split("results/raw/")[-1]
            v = r.get("violations")
            vs = "none" if v == {} else (", ".join(f"{k} x{n}" for k, n in sorted(v.items())) if v else "-")
            md.append(f"| `{name}` | " + " | ".join(str(r["by_src"].get(x, 0)) for x in SRCS)
                      + f" | {vs} | {'; '.join(problems(r)) or 'none'} |")
    if run_url:
        md += ["", f"Histories, env stamps, verdicts and the probe check are in the run's artifacts: {run_url}#artifacts"]
    return "\n".join(md) + "\n"


def main(argv: list[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("raw", nargs="?", default=os.path.join(ROOT, "results", "raw"))
    ap.add_argument("--out")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--markdown")
    ap.add_argument("--probe-check")
    ap.add_argument("--run-url")
    a = ap.parse_args(argv)
    raw, out_path, strict = a.raw, a.out, a.strict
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
    if a.markdown:
        check = None
        if a.probe_check and os.path.exists(a.probe_check):
            with open(a.probe_check, encoding="utf-8") as f:
                check = json.load(f)
        with open(a.markdown, "a", encoding="utf-8") as f:
            f.write(markdown(rows, check, a.run_url))
    if not rows:
        print("::error title=No trial history::the runner wrote no history; see the Trials step")
        return 1
    bad = [r for r in rows if problems(r)]
    if strict and bad:
        for r in bad:
            print(f"::error title=Trial not clean::{r['history']}: {'; '.join(problems(r))}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
