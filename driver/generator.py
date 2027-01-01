"""seed -> op schedule (+ per-arm nemesis plan), with a stable schedule hash.

The op schedule depends only on (row, seed, workers, n_ops); never on the arm, so P, F, A0 and AU run the very same
ops and the runner can assert one schedule_hash per seed across arms. Faults are planned separately per arm.
"""

from __future__ import annotations

import hashlib
import json
import random

from driver.phase_model import PhaseModel
from driver.workloads import workload

ARMS = ("P", "F", "A0", "AU", "CAL")  # CAL: calibration, the P arm's trial kept apart (never counted in S1/S2)
MAX_LIVE = 4


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def schedule_hash(ops: list[dict]) -> str:
    return hashlib.sha256(canonical(ops)).hexdigest()


def _rng(*parts) -> random.Random:
    # str seeds go through sha512 (random seed version 2): stable across runs and PYTHONHASHSEED.
    return random.Random(":".join(str(p) for p in parts))


def random_walk(rng: random.Random, pm: PhaseModel, n_ops: int) -> list[dict]:
    """Uniform choice over the legal (op, machine) pairs, capped at MAX_LIVE machines."""
    for _ in range(n_ops):
        choices = pm.legal_ops()
        if len(pm.machines) >= MAX_LIVE:
            choices = [c for c in choices if c[0] not in ("create", "start_from_point", "fork")]
        op, m = rng.choice(choices)
        args = {}
        if op == "create":
            args["data_disks"] = rng.choice((0, 1))
        elif op == "stop":
            args["force"] = rng.random() < 0.5
        elif op == "start_from_point":
            args["point"] = rng.choice(sorted(pm.points))
        if rng.random() < 0.2:
            args["after_s"] = round(rng.uniform(0, 2), 3)
        pm.apply(op, m, **args)
    return []


def generate(seed: int, row: str | None = None, *, workers: int = 1, n_ops: int = 40) -> dict:
    row = row.lstrip("#") if row else None
    rng = _rng("ops", row or "generic", seed, workers)
    pm = PhaseModel(workers)
    faults = workload(row).build(rng, pm) if row else random_walk(rng, pm, n_ops)
    return {
        "row": row or "generic",
        "seed": seed,
        "workers": workers,
        "ops": pm.ops,
        "faults": faults,  # the row's timed fault plan, as P/F use it
        "lineage_parent": pm.lineage_parent,
        "schedule_hash": schedule_hash(pm.ops),
    }


def nemesis_plan(schedule: dict, arm: str, wall_s: float) -> list[dict]:
    """P/F/CAL: the row's step-keyed faults. A0: none. AU: the same faults at uniform random times in [0, wall_s)."""
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm}")
    if arm == "A0":
        return []
    if arm in ("P", "F", "CAL"):
        return [dict(f) for f in schedule["faults"]]
    rng = _rng("au", schedule["row"], schedule["seed"])
    return [{**f, "trigger": {"on": "uniform", "at_s": round(rng.uniform(0, wall_s), 3)}} for f in schedule["faults"]]
