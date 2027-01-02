"""Release-matrix runner: runs one measurement-queue step (final_idea_v4 measurement_queue) in ABAB blocks.

    python -m matrix.runner step S1 [--block K] [--no-install]      one step, or only its block K (one CI job)
    python -m matrix.runner trial --row 2058 --arm P --release 0.1.20 --seeds 1,2,3 [--no-install]
    python -m matrix.runner replay --seed 7 --release 0.1.20 [--row 2058] [--arm P]

Reads two files and results/gate/gate.json (matrix/gate.py: "usable"):
    --prereg prereg/prereg.yaml   the checker's thresholds, flat: epsilon_rt, epsilon_t, pi, k_inflight, B, epsilon_ev,
                                  delta_pool, M (committed before the first trial); passed to checker.check as is
    --run matrix/run.yaml         how trials run: image (or --image), workers, wall_s, settle_s, observe_s, recorder_port,
                                  void_fraction, seeds, rows {"2058": {P: .., F: ..}}, queue {CAL: .., S1: {rows |
                                  rows_from, arms, n, block}}
Both are validated on load (load_config): a missing threshold, an unknown run key or a nested `params` is refused.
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

from driver.generator import ARMS, generate, nemesis_plan  # noqa: E402
from driver.workloads import workload  # noqa: E402
from matrix.seeds import read_seeds  # noqa: E402 - the one seed-file parser (report/tables.py, the top-up rule)
from store import history  # noqa: E402

RAW = os.path.join(ROOT, "results", "raw")
MAX_RERUNS = 2
PARAMS = ("epsilon_rt", "epsilon_t", "pi", "k_inflight", "B", "epsilon_ev", "delta_pool", "M")  # what checker.check reads
RUN_KEYS = ("image", "workers", "wall_s", "settle_s", "observe_s", "recorder_port", "void_fraction", "seeds", "rows", "queue")


def load_yaml(path: str) -> dict:
    import yaml

    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_config(prereg_path: str, run_path: str, image: str | None = None) -> dict:
    """The runner's cfg: run.yaml's keys plus `params`, the preregistered thresholds. Refuses what would otherwise
    fall back to a default silently."""
    prereg = load_yaml(prereg_path)
    if "params" in prereg:
        raise SystemExit(f"{prereg_path}: thresholds are flat top-level keys, not under 'params'")
    missing = [k for k in PARAMS if not isinstance(prereg.get(k), (int, float)) or isinstance(prereg.get(k), bool)]
    if missing:
        raise SystemExit(f"{prereg_path}: missing or non-numeric thresholds {missing}")
    extra = sorted(set(prereg) - set(PARAMS))
    if extra:
        raise SystemExit(f"{prereg_path}: not a checker threshold: {extra} (run settings go in the run file)")
    run = load_yaml(run_path)
    unknown = sorted(set(run) - set(RUN_KEYS))
    if unknown:
        raise SystemExit(f"{run_path}: unknown keys {unknown}")
    cfg = {**run, "params": {k: prereg[k] for k in PARAMS}, "xparams": history.exploratory_params()}
    if image:
        cfg["image"] = image
    return cfg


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
    return read_seeds(os.path.join(ROOT, cfg.get("seeds", "prereg/seeds.txt")))


def releases_of(cfg: dict, row: str) -> dict:
    given = (cfg.get("rows") or {}).get(row) or {}
    w = workload(row)
    rel = {"P": given.get("P", w.P), "F": given.get("F", w.F)}
    if None in rel.values():  # a promise row (driver/workloads/r246.py) has no P or F: run it with `trial --release`
        raise ValueError(f"row {row} has no P/F release; run it with `trial --release`")
    return {k: str(v) for k, v in rel.items()}


def release_for(cfg: dict, row: str, arm: str) -> str:
    rel = releases_of(cfg, row)
    return rel["F"] if arm == "F" else rel["P"]  # CAL, A0 and AU run on the present release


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


def pool_used(client) -> int | None:
    """Bytes of the cluster's pool in use (virtax Totals.pool_used), or None when it cannot be read."""
    try:
        v = getattr(client.cluster.totals(), "pool_used", None)
    except Exception:  # noqa: BLE001 - an unreadable pool leaves I6c with nothing to judge, it does not fail the trial
        return None
    return int(v) if v is not None else None


def sample_pool(rec, client, head: dict, baseline: int | None, bound_s: float, delta: float,
                sleep=time.sleep, clock=time.monotonic) -> None:
    """I6c: after remove-all, harness `pool` records carrying pool_used, once a second for up to bound_s (B) or
    until usage is back within delta of the trial-start baseline."""
    if baseline is None:
        return
    end = clock() + bound_s
    while True:
        used = pool_used(client)
        if used is not None:
            rec.emit({**head, "kind": "pool", "pool_used": used})
            if abs(used - baseline) <= delta:
                return
        if clock() >= end:
            return
        sleep(1.0)


def env_stamp(cfg, row, arm, release, seed, schedule, client, pool_baseline=None) -> dict:
    running = None
    try:
        v = client.cluster.version()
        running = {k: str(getattr(v, k)) for k in ("commit", "version") if hasattr(v, k)} or str(v)
    except Exception as e:  # noqa: BLE001 - recorded, not fatal: the stamp says what could not be read
        running = f"unreadable: {type(e).__name__}"
    return {"row": row, "arm": arm, "release": release, "seed": seed, "schedule_hash": schedule["schedule_hash"],
            "lineage_parent": schedule["lineage_parent"], "running": running, "pool_baseline": pool_baseline,
            "install": load_json(os.path.join(ROOT, "results", "matrix", release, "install.json")),
            "host_kernel": platform.release(), "host_cpu": platform.processor(), "nested": True,
            "pool": "file", "placement": "single-node" if cfg.get("workers", 1) == 1 else "same-host",
            "wall_s": cfg.get("wall_s", 90), "command": sys.argv, "params": cfg["params"]}


def run_trial(cfg: dict, row: str, arm: str, release: str, seed: int, root: str = RAW,
              schedule: dict | None = None) -> dict:
    """One trial of the seed's schedule, or of `schedule` when given (a shrink candidate, shrink/real.py: a
    sub-schedule of the seed's, with its own hash, so it is not held to the campaign's one hash per seed)."""
    if not cfg.get("image"):
        raise SystemExit("no probe image: set `image` in the run file or pass --image")
    import virtax

    from driver.driver import Driver
    from nemesis.faults import Faults
    from nemesis.triggers import Triggers
    from store.recorder import Recorder

    params = cfg["params"]
    path = history.history_path(root, row, arm, release, seed)
    if history.finished(path):
        return load_json(path[:-6] + ".verdict.json", {"resumed": True})
    if os.path.exists(path):  # a trial cut off by a crash starts again from nothing
        os.replace(path, path + f".crashed-{int(time.time())}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    workers = cfg.get("workers", 1)
    sched = schedule if schedule is not None else generate(seed, row, workers=workers)
    if schedule is None:
        check_hash(row, seed, sched["schedule_hash"])
    wall_s = float(cfg.get("wall_s", 90))
    rec = Recorder(path)
    rec.serve(port=int(cfg.get("recorder_port", 7070)))
    client = virtax.Client()
    head = {"src": "harness", "row": row, "arm": arm, "release": release, "seed": seed,
            "schedule_hash": sched["schedule_hash"]}
    baseline = pool_used(client)  # before any machine of this trial: the pool the trial must give back
    rec.emit({**head, "kind": "trial_start", **({"pool_used": baseline} if baseline is not None else {})})
    faults = Faults(rec, client=client)
    trig = Triggers(nemesis_plan(sched, arm, wall_s), faults, rec)
    drv = Driver(virtax.Client, rec, image=cfg["image"], bound_s=float(params["B"]),
                 workers=workers)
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
    # settled(t) holds only until the next op, so without this hold cleanup's first remove closed the window ~5 ms in
    # and I1b and I6b's settled parts judged almost nothing; the machines keep running and the probe keeps sampling.
    time.sleep(float(cfg.get("observe_s", 10)))
    try:
        drv.cleanup()
        sample_pool(rec, client, head, baseline, float(params["B"]), float(params["delta_pool"]))
    except Exception:  # noqa: BLE001
        harness_error = harness_error or traceback.format_exc(limit=5)
    history.write_env(path, env_stamp(cfg, row, arm, release, seed, sched, client, baseline))
    rec.emit({**head, "kind": "trial_end", "harness_error": harness_error})
    rec.close()
    drv.close()
    client.close()
    verdict = {"harness_error": harness_error, "violations": check(path, cfg),
               # after Stage 1, never counted: report/tables.py reads only `violations` (prereg/exploratory.yaml)
               "exploratory": {"params": cfg["xparams"], "violations": check_exploratory(path, cfg)}}
    dump_json(path[:-6] + ".verdict.json", verdict)
    # Keep only the canary reports a clause can read, gzip, and prove the stored history still gives this verdict.
    differs = history.verify(history.finalize(path), params)
    if differs:
        verdict["harness_error"] = verdict["harness_error"] or f"finalize changed the verdict: {differs}"
        dump_json(path[:-6] + ".verdict.json", verdict)
    return verdict


def check(path: str, cfg: dict):
    import checker  # checker/: pure checker.check(history, env, params) -> [Violation]

    return checker.check(history.fix_lineage(history.read_history(path)), history.read_env(path), cfg["params"])


def check_exploratory(path: str, cfg: dict):
    import checker

    return checker.check_exploratory(history.fix_lineage(history.read_history(path)), history.read_env(path),
                                     cfg["params"], cfg["xparams"])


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


def void_block(blk: dict, root: str = RAW) -> str:
    src = history.trial_dir(root, blk["row"], blk["arm"], blk["release"])
    dst = os.path.join(root, "void", f"{blk['row']}-{blk['arm']}-{blk['release']}-b{blk['block']}-{int(time.time())}")
    os.makedirs(dst, exist_ok=True)
    for seed in blk["seeds"]:
        for suffix in history.TRIAL_SUFFIXES:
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
    ap.add_argument("--prereg", default=os.path.join(ROOT, "prereg", "prereg.yaml"), help="checker thresholds")
    ap.add_argument("--run", default=os.path.join(ROOT, "matrix", "run.yaml"), help="run configuration")
    ap.add_argument("--image", help="probe OCI image; overrides the run file's")
    ap.add_argument("--gate", default=os.path.join(ROOT, "results", "gate", "gate.json"))
    ap.add_argument("--no-install", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("step")
    s.add_argument("step")
    s.add_argument("--block", type=int)
    s.add_argument("--plan-only", action="store_true")
    t = sub.add_parser("trial")
    t.add_argument("--row", required=True)
    t.add_argument("--arm", required=True, choices=ARMS)
    t.add_argument("--release", required=True)
    t.add_argument("--seeds", required=True)
    r = sub.add_parser("replay")
    r.add_argument("--seed", type=int, required=True)
    r.add_argument("--release", required=True)
    r.add_argument("--row", default=None)
    r.add_argument("--arm", default="P", choices=ARMS)
    a = ap.parse_args(argv)
    cfg = load_config(a.prereg, a.run, a.image)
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
