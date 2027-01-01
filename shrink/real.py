"""Shrinking on real virtax: ddmin (shrink/ddmin.py) over the ops of one violating trial's schedule, every candidate
run as a real trial by matrix/runner.py:run_trial on the cluster already installed (the same release).

    python -m shrink.real --row 2058 --arm P --release 0.1.20 --seed S --clause I6a [--repeats 3] [--score 10]
        [--image REF] [--out DIR]

Steps are the ops of the seed's schedule (driver/generator.py:generate). The seed's faults are not shrunk: a fault
triggered by an op (trigger on op_start with that op's op_id) is kept while the op is, every other fault stays as
planned (candidate()). A candidate is a subsequence of the ops, in order, keeping each op's recorded args and symbols;
one that breaks the phase model's rules (legal()) does not reproduce and runs no trial.

Keep rule: a legal candidate reproduces when the clause fires, in a trial with no harness error, in at least
need = repeats // 2 + 1 of `repeats` trials (a strict majority); trials stop once the outcome is decided. The core is
then run `score` more times in trials of its own and reported as k/score with a Wilson 95% interval. docs/method.md
section 9 gives the rule and its cost. Everything goes under DIR (default results/shrink/<row>-<arm>-<release>-<seed>),
outside results/raw, so no shrink trial is ever read as a campaign trial.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from driver.generator import ARMS, generate, schedule_hash  # noqa: E402
from driver.phase_model import AFTER, LEGAL_FROM, PhaseModel  # noqa: E402
from shrink.ddmin import ddmin  # noqa: E402
from shrink.replay import reproduces, score  # noqa: E402


def legal(ops: list[dict], workers: int = 1) -> bool:
    """Would every op of this subsequence still be legal, by driver/phase_model.py's rules, with its recorded symbols?
    Sizes are not checked: a subsequence of one disk's grows still only enlarges it."""
    machines: dict[str, dict] = {}
    points: set[str] = set()
    disks: set[str] = set()

    def new(m, devices=()):
        machines[m] = {"phase": "running", "devices": set(devices), "moved": False}

    for o in ops:
        op, m, a = o["op"], o["machine"], o["args"]
        if op == "create":
            new(m, a.get("disks", {}))
            disks.update(a.get("disks", {}).values())
            continue
        if op == "start_from_point":
            if o["point"] not in points:
                return False
            new(m)  # as PhaseModel: a machine from a point has no data devices of its own
            continue
        if op == "grow":
            if a["disk"] not in disks and a["disk"] not in {PhaseModel.probe_disk(x) for x in machines}:
                return False
            continue
        if op == "remove" and m is None:  # point.remove
            if o["point"] not in points:
                return False
            points.discard(o["point"])
            continue
        st = machines.get(m)
        if st is None or st["phase"] not in LEGAL_FROM.get(op, ()):
            return False
        if op in ("move", "back") and workers < 2:
            return False
        if (op == "back" and not st["moved"]) or (op == "unplug" and a["name"] not in st["devices"]):
            return False
        if op in ("capture", "fork"):
            points.add(o["point"])
        if op == "fork":
            new(a["child"])
        elif op in ("move", "back"):
            st["moved"] = op == "move"
        elif op == "plug":
            st["devices"].add(a["name"])
            disks.add(a["disk"])
        elif op == "unplug":
            st["devices"].discard(a["name"])
        if op in AFTER:
            st["phase"] = "stopping" if op == "stop" and a.get("wait") is False else AFTER[op]
            if op in ("stop", "start", "hibernate", "wake", "remove"):
                st["moved"] = False
        if op == "remove":
            del machines[m]
    return True


def candidate(sched: dict, ops: list[dict]) -> dict:
    """The schedule of a candidate: its ops, the faults that still apply, and its own hash."""
    dropped = {o["op_id"] for o in sched["ops"]} - {o["op_id"] for o in ops}
    # a fault keyed to a dropped op can never fire; one keyed to a cleanup op (c0...) or to no op still applies
    faults = [dict(f) for f in sched["faults"] if f["trigger"].get("op_id") not in dropped]
    return {**sched, "ops": [dict(o) for o in ops], "faults": faults, "schedule_hash": schedule_hash(ops),
            "shrunk_from": sched["schedule_hash"]}


def fired(verdict: dict, clause: str) -> bool:
    return not verdict.get("harness_error") and any(v.get("clause") == clause for v in verdict.get("violations", ()))


def run_shrink(sched: dict, clause: str, run, out: str, *, repeats: int = 3, score_n: int = 10,
               workers: int = 1) -> dict:
    """run(candidate_schedule, root) -> verdict runs one real trial with its files under root. Returns the report
    (also written to out/report.json, the core to out/core.json)."""
    need = repeats // 2 + 1
    trials: list[dict] = []

    def replay_in(phase):
        def replay(ops, attempt):
            cand = candidate(sched, ops)
            root = os.path.join(out, phase, f"{cand['schedule_hash'][:16]}-{attempt}")
            try:
                verdict = run(cand, root)
            except Exception:  # noqa: BLE001 - a trial that crashed shows nothing: it does not reproduce
                verdict = {"harness_error": traceback.format_exc(limit=5), "violations": []}
            hit = fired(verdict, clause)
            trials.append({"phase": phase, "ops": [o["op_id"] for o in ops], "attempt": attempt, "root": root,
                           "fired": hit, "clauses": sorted({v.get("clause") for v in verdict.get("violations", ())}),
                           "harness_error": verdict.get("harness_error")})
            return hit
        return replay

    illegal: list[list[str]] = []

    def test(ops):
        if not legal(ops, workers):
            illegal.append([o["op_id"] for o in ops])
            return False
        return reproduces(replay_in("shrink"), ops, repeats, need)

    report = {"row": sched["row"], "seed": sched["seed"], "clause": clause,
              "rule": {"need": need, "repeats": repeats, "score": score_n},
              "original": {"ops": [o["op_id"] for o in sched["ops"]], "len": len(sched["ops"]),
                           "schedule_hash": sched["schedule_hash"]}}
    try:
        core = ddmin(list(sched["ops"]), test)
    except ValueError as e:  # the full schedule does not reproduce by the keep rule
        report.update(status="not_reproduced", error=str(e), trials=trials, illegal=illegal)
        _dump(os.path.join(out, "report.json"), report)
        return report
    result = score(replay_in("score"), core, score_n)
    core_sched = candidate(sched, core)
    report.update(status="shrunk", core={"ops": [o["op_id"] for o in core], "len": len(core),
                                         "schedule_hash": core_sched["schedule_hash"]},
                  score=result, trials=trials, illegal=illegal,
                  trials_run={p: sum(t["phase"] == p for t in trials) for p in ("shrink", "score")})
    _dump(os.path.join(out, "core.json"), core_sched)
    _dump(os.path.join(out, "report.json"), report)
    return report


def _dump(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, sort_keys=True)


def markdown(rep: dict, arm: str, release: str) -> str:
    head = f"## Shrink #{rep['row']} {arm} {release}, seed {rep['seed']}, clause {rep['clause']}\n\n"
    r = rep["rule"]
    rule = f"Keep rule: fires in >= {r['need']} of {r['repeats']} trials; core scored in {r['score']} fresh trials.\n\n"
    if rep["status"] != "shrunk":
        return head + rule + f"**Not shrunk:** {rep['error']} ({len(rep['trials'])} trials run).\n"
    s = rep["score"]
    lines = [head, rule,
             f"- ops: {rep['original']['len']} -> {rep['core']['len']} ({', '.join(rep['core']['ops'])})\n",
             f"- core fires in {s['k']}/{s['n']} (Wilson 95% {s['wilson95'][0]:.2f} to {s['wilson95'][1]:.2f})\n",
             f"- trials: {rep['trials_run']['shrink']} shrinking, {rep['trials_run']['score']} scoring; "
             f"{len(rep['illegal'])} illegal candidates skipped\n"]
    return "".join(lines)


def main(argv=None) -> int:
    from matrix import runner

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--prereg", default=os.path.join(ROOT, "prereg", "prereg.yaml"))
    ap.add_argument("--run", default=os.path.join(ROOT, "matrix", "run.yaml"))
    ap.add_argument("--image", help="probe OCI image; overrides the run file's")
    ap.add_argument("--row", required=True)
    ap.add_argument("--arm", required=True, choices=ARMS)
    ap.add_argument("--release", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--clause", required=True)
    ap.add_argument("--repeats", type=int, default=3, help="trials per candidate (the keep rule's r)")
    ap.add_argument("--score", type=int, default=10, help="fresh trials of the core")
    ap.add_argument("--out")
    ap.add_argument("--markdown", help="also write the summary here (e.g. $GITHUB_STEP_SUMMARY)")
    a = ap.parse_args(argv)
    if a.repeats < 1 or a.score < 1:
        raise SystemExit("--repeats and --score must be at least 1")
    row, release = a.row.lstrip("#"), a.release.lstrip("v")
    cfg = runner.load_config(a.prereg, a.run, a.image)
    workers = cfg.get("workers", 1)
    sched = generate(a.seed, row, workers=workers)
    out = a.out or os.path.join(ROOT, "results", "shrink", f"{row}-{a.arm}-{release}-{a.seed}")
    rep = run_shrink(sched, a.clause, lambda cand, root: runner.run_trial(
        cfg, row, a.arm, release, a.seed, root=root, schedule=cand), out,
        repeats=a.repeats, score_n=a.score, workers=workers)
    md = markdown(rep, a.arm, release)
    print(md)
    if a.markdown:
        with open(a.markdown, "a", encoding="utf-8") as f:
            f.write(md)
    return 0 if rep["status"] == "shrunk" else 1


if __name__ == "__main__":
    sys.exit(main())
