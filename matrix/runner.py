"""Release-matrix runner: runs one measurement-queue step (final_idea_v4 measurement_queue) in ABAB blocks.

    python -m matrix.runner step Q3 [--block K] [--no-install]      one step, or only its block K (one CI job)
    python -m matrix.runner trial --row 2058 --arm P --release 0.1.20 --seeds 1,2,3 [--no-install]
    python -m matrix.runner replay --seed 7 --release 0.1.20 [--row 2058] [--arm P]

Reads prereg/prereg.yaml (committed before the first trial) and results/gate/gate.json (matrix/gate.py: "usable").
prereg.yaml keys used here:
    params: {epsilon_rt, epsilon_t, pi, k_inflight, B, delta_pool, M}      passed to checker.check as is
    image: <probe OCI image>     wall_s: <W per trial>     settle_s: <after the schedule>
    seeds: prereg/seeds.txt      void_fraction: 0.10       recorder_port: 7070     workers: 1
    rows: {"2058": {P: 0.1.20, F: 0.1.21}, ...}   (default: P/F from driver/workloads/r<row>.py)
    queue: {Q2: {rows: [...] | rows_from: prereg/s1.yaml, arms: [P, F], n: 50, block: 10}, ...}
Blocks alternate arms (P, F, P, F ...); each block starts with a fresh install (matrix/install.sh, which needs a
fresh runner because virtax has no uninstall). A block with more than void_fraction harness errors is voided: its
files move to results/raw/void/, it is listed in blocks.json, and it is run again. Finished trials (history holds
harness trial_end) are skipped, so a crashed run resumes where it stopped.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from driver.generator import generate, nemesis_plan  # noqa: E402
from driver.workloads import workload  # noqa: E402
from store import history  # noqa: E402

RAW = os.path.join(ROOT, "results", "raw")
MAX_RERUNS = 2


def load_yaml(path: str) -> dict:
    import yaml

    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_json(path: str, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def dump_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
    os.replace(path + ".tmp", path)


def seeds_of(cfg: dict) -> list[int]:
    with open(os.path.join(ROOT, cfg.get("seeds", "prereg/seeds.txt")), encoding="utf-8") as f:
        return [int(x) for x in f.read().split() if not x.startswith("#")]


def releases_of(cfg: dict, row: str) -> dict:
    given = (cfg.get("rows") or {}).get(row) or {}
    w = workload(row)
    return {"P": str(given.get("P", w.P)), "F": str(given.get("F", w.F))}


def release_for(cfg: dict, row: str, arm: str) -> str:
    rel = releases_of(cfg, row)
    return rel["F"] if arm == "F" else rel["P"]  # A0 and AU run on the present release


def plan(cfg: dict, gate: dict, step: str) -> dict:
    """Blocks of a queue step, in run order: [{block, row, arm, release, seeds}], plus rows not runnable."""
    spec = cfg["queue"][step]
    rows = spec.get("rows") or load_yaml(os.path.join(ROOT, spec["rows_from"]))["rows"]
    rows = [str(r).lstrip("#") for r in rows]
    usable = set(gate.get("usable", []))
    seeds, arms, n, size = seeds_of(cfg), spec["arms"], int(spec["n"]), int(spec.get("block", spec["n"]))
    if len(seeds) < n:
        raise SystemExit(f"seeds.txt has {len(seeds)} seeds, step {step} needs {n}")
    blocks, skipped = [], []
    for row in rows:
        need = {release_for(cfg, row, a) for a in arms}
        if not need <= usable:
            skipped.append({"row": row, "not_usable": sorted(need - usable)})
            continue
        for b in range(0, n, size):
            for arm in arms:  # ABAB: arms alternate block by block
                blocks.append({"row": row, "arm": arm, "release": release_for(cfg, row, arm),
                               "seeds": seeds[b:b + size]})
    for i, blk in enumerate(blocks):
        blk["block"] = i
    return {"step": step, "blocks": blocks, "not_runnable": skipped}


# --- install -------------------------------------------------------------------------------------------------------
def install(release: str, row: str) -> None:
    env = {**os.environ, "VIRTAX_VERSION": release, **getattr(workload(row), "INSTALL_ENV", {})}
    subprocess.run(["bash", os.path.join(ROOT, "matrix", "install.sh")], cwd=ROOT, env=env, check=True)
    out = subprocess.run(["bash", "-c", "source .virtax/env && env -0"], cwd=ROOT, check=True,
                         capture_output=True).stdout.decode()
    for line in out.split("\0"):
        k, _, v = line.partition("=")
        if k in ("VIRTAX_API", "VIRTAX_API_KEY", "PATH"):
            os.environ[k] = v


# --- one trial -----------------------------------------------------------------------------------------------------
def check_hash(row: str, seed: int, h: str) -> None:
    """Same seed -> same schedule in every arm and release, asserted across the whole campaign."""
    path = os.path.join(RAW, row, "hashes.json")
    hashes = load_json(path, {})
    if hashes.setdefault(str(seed), h) != h:
        raise AssertionError(f"schedule hash for {row}/{seed} changed: {hashes[str(seed)]} != {h}")
    dump_json(path, hashes)


def env_stamp(cfg, row, arm, release, seed, schedule, client) -> dict:
    running = None
    try:
        v = client.cluster.version()
        running = {k: str(getattr(v, k)) for k in ("commit", "version") if hasattr(v, k)} or str(v)
    except Exception as e:  # noqa: BLE001 - recorded, not fatal: the stamp says what could not be read
        running = f"unreadable: {type(e).__name__}"
    return {"row": row, "arm": arm, "release": release, "seed": seed, "schedule_hash": schedule["schedule_hash"],
            "lineage_parent": schedule["lineage_parent"], "running": running,
            "install": load_json(os.path.join(ROOT, "results", "matrix", release, "install.json")),
            "host_kernel": platform.release(), "host_cpu": platform.processor(), "nested": True,
            "pool": "file", "placement": "single-node" if cfg.get("workers", 1) == 1 else "same-host",
            "wall_s": cfg.get("wall_s", 90), "command": sys.argv, "params": cfg.get("params", {})}


def run_trial(cfg: dict, row: str, arm: str, release: str, seed: int, root: str = RAW) -> dict:
    import virtax

    from driver.driver import Driver
    from nemesis.faults import Faults
    from nemesis.triggers import Triggers
    from store.recorder import Recorder

    path = history.history_path(root, row, arm, release, seed)
    if history.finished(path):
        return load_json(path[:-6] + ".verdict.json", {"resumed": True})
    if os.path.exists(path):  # a trial cut off by a crash starts again from nothing
        os.replace(path, path + f".crashed-{int(time.time())}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    workers = cfg.get("workers", 1)
    sched = generate(seed, row, workers=workers)
    check_hash(row, seed, sched["schedule_hash"])
    wall_s = float(cfg.get("wall_s", 90))
    rec = Recorder(path)
    rec.serve(port=int(cfg.get("recorder_port", 7070)))
    client = virtax.Client()
    head = {"src": "harness", "row": row, "arm": arm, "release": release, "seed": seed,
            "schedule_hash": sched["schedule_hash"]}
    rec.emit({**head, "kind": "trial_start"})
    faults = Faults(rec, client=client)
    trig = Triggers(nemesis_plan(sched, arm, wall_s), faults, rec)
    drv = Driver(virtax.Client, rec, image=cfg["image"], bound_s=float(cfg.get("params", {}).get("B", 120)),
                 workers=workers, probe_env={"BACKSIGHT_ECHO": cfg["echo"]} if cfg.get("echo") else None)
    harness_error = None
    t0 = time.monotonic()
    try:
        rec.follow_events(client)
        trig.arm()
        drv.run(sched)
        time.sleep(max(0.0, wall_s - (time.monotonic() - t0)))
    except Exception:  # noqa: BLE001 - not a virtax answer: the trial is a harness error, counted for voiding
        harness_error = traceback.format_exc(limit=5)
    finally:
        trig.cancel()
        faults.heal()
    time.sleep(float(cfg.get("settle_s", 5)))
    rec.emit({**head, "kind": "settled"})
    try:
        drv.cleanup()
    except Exception:  # noqa: BLE001
        harness_error = harness_error or traceback.format_exc(limit=5)
    history.write_env(path, env_stamp(cfg, row, arm, release, seed, sched, client))
    rec.emit({**head, "kind": "trial_end", "harness_error": harness_error})
    rec.close()
    drv.close()
    client.close()
    verdict = {"harness_error": harness_error, "violations": check(path, cfg)}
    dump_json(path[:-6] + ".verdict.json", verdict)
    return verdict


def check(path: str, cfg: dict):
    import checker  # checker/: pure checker.check(history, env, params) -> [Violation]

    return checker.check(history.fix_lineage(history.read_history(path)), history.read_env(path), cfg.get("params", {}))


# --- blocks --------------------------------------------------------------------------------------------------------
def run_block(cfg: dict, step: str, blk: dict, do_install: bool) -> dict:
    if do_install:
        install(blk["release"], blk["row"])
    errors = 0
    for seed in blk["seeds"]:
        v = run_trial(cfg, blk["row"], blk["arm"], blk["release"], seed)
        errors += bool(v.get("harness_error"))
    frac = errors / max(1, len(blk["seeds"]))
    return {"harness_errors": errors, "void": frac > float(cfg.get("void_fraction", 0.10))}


def void_block(blk: dict) -> str:
    src = history.trial_dir(RAW, blk["row"], blk["arm"], blk["release"])
    dst = os.path.join(RAW, "void", f"{blk['row']}-{blk['arm']}-{blk['release']}-b{blk['block']}-{int(time.time())}")
    os.makedirs(dst, exist_ok=True)
    for seed in blk["seeds"]:
        for suffix in (".jsonl", ".env.json", ".verdict.json"):
            f = os.path.join(src, f"{seed}{suffix}")
            if os.path.exists(f):
                shutil.move(f, dst)
    return dst


def run_step(cfg: dict, gate: dict, step: str, only: int | None, do_install: bool) -> dict:
    p = plan(cfg, gate, step)
    state_path = os.path.join(RAW, f"{step}-blocks.json")
    state = load_json(state_path, {"plan": p, "done": {}, "voided": []})
    dump_json(state_path, state)
    for blk in p["blocks"]:
        key = str(blk["block"])
        if (only is not None and blk["block"] != only) or key in state["done"]:
            continue
        for attempt in range(MAX_RERUNS + 1):
            out = run_block(cfg, step, blk, do_install)
            if not out["void"]:
                state["done"][key] = out
                break
            state["voided"].append({**blk, **out, "moved_to": void_block(blk), "attempt": attempt})
            dump_json(state_path, state)
        dump_json(state_path, state)
    return state


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prereg", default=os.path.join(ROOT, "prereg", "prereg.yaml"))
    ap.add_argument("--gate", default=os.path.join(ROOT, "results", "gate", "gate.json"))
    ap.add_argument("--no-install", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("step")
    s.add_argument("step")
    s.add_argument("--block", type=int)
    s.add_argument("--plan-only", action="store_true")
    t = sub.add_parser("trial")
    t.add_argument("--row", required=True)
    t.add_argument("--arm", required=True, choices=("P", "F", "A0", "AU"))
    t.add_argument("--release", required=True)
    t.add_argument("--seeds", required=True)
    r = sub.add_parser("replay")
    r.add_argument("--seed", type=int, required=True)
    r.add_argument("--release", required=True)
    r.add_argument("--row", default=None)
    r.add_argument("--arm", default="P", choices=("P", "F", "A0", "AU"))
    a = ap.parse_args(argv)
    cfg = load_yaml(a.prereg)
    if a.cmd == "step":
        gate = load_json(a.gate)
        if gate is None:
            raise SystemExit(f"{a.gate} is missing: run the gate (matrix/gate.py) first")
        if a.plan_only:
            print(json.dumps(plan(cfg, gate, a.step), indent=2))
            return 0
        print(json.dumps(run_step(cfg, gate, a.step, a.block, not a.no_install)["done"], indent=2))
        return 0
    if not a.row:
        raise SystemExit("replay needs --row: a seed alone does not name the workload")
    if not a.no_install:
        install(a.release.lstrip("v"), a.row.lstrip("#"))
    if a.cmd == "trial":
        for seed in (int(x) for x in a.seeds.split(",")):
            print(json.dumps({"seed": seed, **run_trial(cfg, a.row.lstrip("#"), a.arm, a.release.lstrip("v"), seed)}))
        return 0
    # replay: a fresh history under results/raw/replay/, never mixed into the campaign's counts
    out = run_trial(cfg, a.row.lstrip("#"), a.arm, a.release.lstrip("v"), a.seed,
                    root=os.path.join(RAW, "replay", str(int(time.time()))))
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
