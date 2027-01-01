"""Determinism and legality of driver/generator.py (no cluster, no SDK)."""

import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from driver.generator import ARMS, generate, nemesis_plan  # noqa: E402
from driver.phase_model import OPS, Illegal, PhaseModel  # noqa: E402
from driver.workloads import ROWS  # noqa: E402

CASES = [(r, s) for r in (None, *ROWS) for s in (0, 1, 7, 12345)]


@pytest.mark.parametrize("row,seed", CASES)
def test_same_seed_same_hash(row, seed):
    a, b = generate(seed, row), generate(seed, row)
    assert a["schedule_hash"] == b["schedule_hash"] and a["ops"] == b["ops"]


def test_hash_stable_across_processes():
    """A new interpreter with another PYTHONHASHSEED gives the same hashes (no dict/set order leaks in)."""
    code = ("import sys; sys.path.insert(0, %r); from driver.generator import generate; "
            "print(','.join(generate(s, r)['schedule_hash'] for r in (None, '2058', '3073') for s in (0, 9)))" % ROOT)
    outs = {subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                           env={**os.environ, "PYTHONHASHSEED": str(h)}).stdout for h in (1, 2)}
    here = ",".join(generate(s, r)["schedule_hash"] for r in (None, "2058", "3073") for s in (0, 9))
    assert outs == {here + "\n"}


def test_seeds_differ():
    assert len({generate(s)["schedule_hash"] for s in range(20)}) == 20
    assert len({generate(s, "2447")["schedule_hash"] for s in range(20)}) > 1


@pytest.mark.parametrize("row", ROWS)
def test_arms_share_the_schedule(row):
    s = generate(3, row)
    plans = {arm: nemesis_plan(s, arm, 90) for arm in ARMS}
    assert plans["A0"] == [] and plans["P"] == plans["F"] == s["faults"]
    assert [p["fault"] for p in plans["AU"]] == [p["fault"] for p in plans["P"]]
    assert all(0 <= p["trigger"]["at_s"] < 90 for p in plans["AU"])
    assert nemesis_plan(s, "AU", 90) == plans["AU"]  # AU timing is seeded too
    # the arm never enters the op schedule, so the runner's per-seed hash assertion holds across arms
    assert generate(3, row)["schedule_hash"] == s["schedule_hash"]


def replay_legal(schedule):
    """Replay every op through a fresh PhaseModel; raises Illegal on the first op that is not legal."""
    pm = PhaseModel(schedule["workers"])
    for o in schedule["ops"]:
        assert o["op"] in OPS
        args = {k: v for k, v in o["args"].items() if k not in ("lineage", "disks", "child", "sym")}
        if o["op"] == "create":
            args["data_disks"] = len(o["args"].get("disks", {}))
        if o["op"] == "start_from_point" or (o["op"] == "remove" and o["machine"] is None):
            args["point"] = o["point"]
        if o["op"] in ("plug",):
            args.pop("disk", None)
        if o["op"] == "unplug":
            args.pop("disk", None)
        got = pm.apply(o["op"], o["machine"], **args)
        assert (got["machine"], got["point"]) == (o["machine"], o["point"])
    return pm


@pytest.mark.parametrize("row,seed", CASES)
def test_only_legal_ops(row, seed):
    s = generate(seed, row)
    assert s["ops"], "empty schedule"
    replay_legal(s)


@pytest.mark.parametrize("seed", range(50))
def test_random_walk_respects_phases(seed):
    s = generate(seed, n_ops=80)
    pm = replay_legal(s)
    assert len(pm.machines) <= 4


def test_single_node_never_moves():
    for seed in range(100):
        assert not {o["op"] for o in generate(seed, n_ops=60)["ops"]} & {"move", "back"}


def test_two_workers_can_move():
    assert any(o["op"] == "move" for seed in range(50) for o in generate(seed, workers=2, n_ops=60)["ops"])


@pytest.mark.parametrize("op,phase", [("wake", "running"), ("resume", "running"), ("start", "running"),
                                      ("remove", "running"), ("pause", "paused"), ("unplug", "running")])
def test_illegal_ops_refused(op, phase):
    pm = PhaseModel()
    pm.apply("create")
    if phase == "paused":
        pm.apply("pause", "m0")
    with pytest.raises(Illegal):
        pm.apply(op, "m0")


def test_lineage_parent_follows_points():
    s = generate(0, "2980")
    assert len(s["lineage_parent"]) >= 2 and set(s["lineage_parent"].values()) == {"L0"}
    fork = PhaseModel()
    fork.apply("create")
    fork.apply("fork", "m0")
    fork.apply("fork", "m1")
    fork.apply("fork", "m2")
    assert fork.lineage_parent == {"L1": "L0", "L2": "L1", "L3": "L2"}  # depth-3 chain


def test_row_workloads_carry_their_trigger():
    ops = lambda r: [o["op"] for o in generate(0, r)["ops"]]  # noqa: E731
    assert ops("2058")[:4] == ["create", "capture", "capture", "plug"]
    assert ops("2051")[1:4] == ["unplug", "hibernate", "wake"]
    assert ops("1987").count("capture") == 64
    assert generate(0, "2821")["faults"][0]["target"] == "virtax-storage"
    burst = [o for o in generate(0, "3073")["ops"] if o["args"].get("group") == "burst"]
    assert len(burst) >= 4
