"""The glue between ddmin and real trials (shrink/real.py), with a fake trial runner in place of virtax."""
import json
import os

import pytest

from driver.generator import generate
from driver.workloads import ROWS
from shrink.real import candidate, legal, markdown, run_shrink
from shrink.replay import reproduces


@pytest.mark.parametrize("row", ROWS)
def test_every_workload_schedule_is_legal(row):
    for seed in range(5):
        assert legal(generate(seed, row)["ops"])


def test_random_walks_are_legal():
    for seed in range(50):
        assert legal(generate(seed, None, n_ops=60)["ops"])


def test_illegal_subsequences():
    ops = generate(1, "2058")["ops"]  # create, capture, capture, plug, start from p1's twin p2, start from p1
    ids = {o["op_id"]: o for o in ops}
    assert [o["op"] for o in ops] == ["create", "capture", "capture", "plug", "start_from_point", "start_from_point"]
    assert not legal(ops[1:])  # no machine to capture
    assert not legal([ids["o0"], ids["o1"], ids["o3"], ids["o4"]])  # starts from p1's sibling, never captured
    assert legal([ids["o0"], ids["o2"], ids["o3"], ids["o4"]])
    assert legal(ops[:1])


def test_phase_rules_after_a_drop():
    ops = [{"op_id": "o0", "op": "create", "machine": "m0", "point": None, "args": {"disks": {}}},
           {"op_id": "o1", "op": "stop", "machine": "m0", "point": None, "args": {}},
           {"op_id": "o2", "op": "start", "machine": "m0", "point": None, "args": {}},
           {"op_id": "o3", "op": "remove", "machine": "m0", "point": None, "args": {}}]
    assert legal(ops[:2]) and legal(ops[:3])
    assert not legal([ops[0], ops[2]])  # start of a running machine
    assert not legal([ops[0], ops[1], ops[2], ops[3]])  # remove of a running machine
    assert legal([ops[0], ops[1], ops[3]])


def test_faults_follow_their_op():
    sched = generate(3, "2821")  # one fault, on the grow's op_start
    grow = next(o for o in sched["ops"] if o["op"] == "grow")
    kept = candidate(sched, sched["ops"])
    assert kept["faults"] == sched["faults"] and kept["schedule_hash"] == sched["schedule_hash"]
    without = candidate(sched, [o for o in sched["ops"] if o is not grow])
    assert without["faults"] == [] and without["schedule_hash"] != sched["schedule_hash"]
    assert without["shrunk_from"] == sched["schedule_hash"]
    cleanup_keyed = generate(3, "2726")  # its fault waits for the cleanup's first op, never a schedule op
    assert candidate(cleanup_keyed, cleanup_keyed["ops"][:1])["faults"] == cleanup_keyed["faults"]


def test_need_of_r_stops_when_decided():
    calls = []

    def rep(s, a):
        calls.append(a)
        return a in s

    assert reproduces(rep, {0, 1}, 3, need=2) and calls == [0, 1]
    calls.clear()
    assert not reproduces(rep, set(), 3, need=2) and calls == [0, 1]  # 0 of 2: the third cannot make 2
    calls.clear()
    assert reproduces(rep, {1, 2}, 3, need=2) and calls == [0, 1, 2]
    with pytest.raises(ValueError):
        reproduces(rep, set(), 3, need=4)


def fake_run(core_ids, fire_attempts=None, runs=None):
    """A trial fires I6a iff every core op is in the candidate and the attempt (from the root's name) is a firing one."""
    def run(cand, root):
        attempt = int(root.rsplit("-", 1)[1])
        if runs is not None:
            runs.append((root, [o["op_id"] for o in cand["ops"]]))
        ids = {o["op_id"] for o in cand["ops"]}
        hit = core_ids <= ids and (fire_attempts is None or attempt in fire_attempts)
        return {"harness_error": None, "violations": [{"clause": "I6a", "record_ids": [], "detail": ""}] if hit else []}
    return run


def test_shrinks_2058_to_its_core(tmp_path):
    sched = generate(1, "2058")
    runs = []
    rep = run_shrink(sched, "I6a", fake_run({"o0", "o2", "o3", "o4"}, runs=runs), str(tmp_path), repeats=3, score_n=4)
    assert rep["status"] == "shrunk"
    assert rep["core"]["ops"] == ["o0", "o2", "o3", "o4"] and rep["original"]["len"] == 6
    assert rep["score"]["k"] == 4 and rep["score"]["n"] == 4
    assert all(legal([o for o in sched["ops"] if o["op_id"] in ids]) for _, ids in runs)  # no illegal one ran
    shrink_roots = {r for r, _ in runs if os.sep + "shrink" + os.sep in r}
    score_roots = {r for r, _ in runs if os.sep + "score" + os.sep in r}
    assert len(score_roots) == 4 and not shrink_roots & score_roots  # scored in fresh trials
    assert rep["trials_run"] == {"shrink": len(shrink_roots), "score": 4}
    core = json.loads((tmp_path / "core.json").read_text())
    assert [o["op_id"] for o in core["ops"]] == rep["core"]["ops"] and core["shrunk_from"] == sched["schedule_hash"]
    assert json.loads((tmp_path / "report.json").read_text())["core"] == rep["core"]
    assert "6 -> 4" in markdown(rep, "P", "0.1.20")


def test_majority_rule_drops_a_one_in_three_candidate(tmp_path):
    sched = generate(1, "2058")
    rep = run_shrink(sched, "I6a", fake_run({"o0"}, fire_attempts={2}), str(tmp_path), repeats=3, score_n=2)
    assert rep["status"] == "not_reproduced" and "does not reproduce" in rep["error"]
    assert [t["attempt"] for t in rep["trials"]] == [0, 1]  # stopped once 2 of 3 was out of reach
    assert "Not shrunk" in markdown(rep, "P", "0.1.20")


def test_other_clause_or_harness_error_does_not_count(tmp_path):
    sched = generate(1, "2058")

    def run(cand, root):
        if root.endswith("-0"):
            raise RuntimeError("recorder port busy")
        return {"harness_error": None, "violations": [{"clause": "I6b"}]}

    rep = run_shrink(sched, "I6a", run, str(tmp_path), repeats=1)
    assert rep["status"] == "not_reproduced"
    assert "recorder port busy" in rep["trials"][0]["harness_error"]
