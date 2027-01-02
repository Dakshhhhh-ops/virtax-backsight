import json
import os
import shutil

from report import exploratory as X
from store.history import trial_dir


def _root(tmp_path):
    os.makedirs(tmp_path / "prereg")
    for f in ("exploratory.yaml", "seeds.txt"):
        shutil.copy(os.path.join(X.ROOT, "prereg", f), tmp_path / "prereg" / f)
    return str(tmp_path)


def _write(root, row, arm, rel, verdicts, first=0):
    from matrix.seeds import read_seeds
    seeds = read_seeds(os.path.join(root, "prereg", "seeds.txt"))
    d = trial_dir(os.path.join(root, "results", "exploratory"), row, arm, rel)
    os.makedirs(d, exist_ok=True)
    for i, v in enumerate(verdicts):
        with open(os.path.join(d, f"{seeds[first + i]}.verdict.json"), "w") as f:
            json.dump(v, f)


def _v(x=(), s1=(), harness=None):
    return {"harness_error": harness, "violations": [{"clause": c} for c in s1],
            "exploratory": [{"clause": c} for c in x]}


def test_bug_row_compares_its_releases_and_promise_row_gives_a_bound(tmp_path):
    root = _root(tmp_path)
    _write(root, "#3052", "CAL", "0.1.26", [_v(["I6d"])] * 3 + [_v(["I6d"], ["I1d"]), _v(harness="probe lost")])
    _write(root, "#3052", "CAL", "0.1.26", [_v(["I6d"])] * 2, first=10)  # a second block
    _write(root, "#3052", "CAL", "0.1.26", [_v(["I6d"])], first=30)  # past n_per_arm (30): not counted
    _write(root, "#3052", "F", "0.1.27", [_v()] * 4)
    _write(root, "#3052", "F", "0.1.27", [_v()] * 2, first=10)
    _write(root, "#246", "A0", "0.1.29", [_v(), _v(["I6f"])])  # another clause is not the row's
    rows = {l.split("|")[1].strip(): l for l in X.build(root).splitlines() if l.startswith("| #")}
    assert "| 0.1.26: 6/6 (4/4, 2/2) | 0.1.27: 0/6 (0/4, 0/2) | 0.0011 | 0.17 (0.17) | I1d |" in rows["#3052"]
    assert "promise, no bug: 0/2 on 0.1.29 (rate at most 0.776)" in rows["#246"]


def test_a_row_with_no_trials_says_so(tmp_path):
    rows = {l.split("|")[1].strip(): l for l in X.build(_root(tmp_path)).splitlines() if l.startswith("| #")}
    assert "not run" in rows["#3052"] and "not run" in rows["#246"]


def test_a_row_whose_clause_is_a_stage_1_clause_counts_it_from_the_stage_1_violations(tmp_path):
    root = _root(tmp_path)
    _write(root, "#1992", "P", "0.1.19", [_v(s1=["I6a"])] * 3 + [_v()])
    _write(root, "#1992", "F", "0.1.20", [_v(s1=["I1b"])] * 2)
    rows = {l.split("|")[1].strip(): l for l in X.build(root).splitlines() if l.startswith("| #")}
    assert "| 0.1.19: 3/4 (3/4) | 0.1.20: 0/2 (0/2) |" in rows["#1992"]


def test_walk_row_counts_false_alarm_trials_apart_from_the_virtax_and_harness_hits(tmp_path):
    root = _root(tmp_path)
    _write(root, "walk", "A0", "0.1.29", [_v(s1=["I5"]), _v(s1=["I6c"]), _v(s1=["I1b", "I5"]), _v(), _v(harness="pull")])
    row = next(l for l in X.build(root).splitlines() if l.startswith("| walk"))
    assert "4 valid trials; clauses that fired: `I1b` 1/4, `I5` 2/4, `I6c` 1/4" in row
    assert "checker false alarms in 1 of 4 trials; `I5` a virtax finding, `I6c` a harness fault |" in row


def test_walkf_row_counts_its_own_cal_trials_and_links_its_prediction(tmp_path):
    from report import walkf
    root = _root(tmp_path)
    assert "| walkf | any | blind walk with storage faults on 0.1.29: not run |" in X.build(root)
    assert walkf.build(root).endswith("Not run.\n")
    _write(root, "walkf", "CAL", "0.1.29", [_v(s1=["I5"]), _v(s1=["I6a", "I5"]), _v(), _v(harness="pull")])
    _write(root, "walkf", "CAL", "0.1.29", [_v(s1=["I3a"])], first=30)  # past n_per_arm (30): not counted
    row = next(l for l in X.build(root).splitlines() if l.startswith("| walkf"))
    assert "3 valid trials; clauses that fired: `I5` 2/3, `I6a` 1/3. Prediction and reading: [walkf.md](../../docs/walkf.md) |" in row
    t = walkf.build(root)
    assert "| `I5` | 2/3 |" in t and "| `I6a` | 1/3 |" in t and "I3a" not in t.split("## checker.revised")[0]
    assert "No history is local: not judged." in t  # verdicts only: check_revised needs the histories
