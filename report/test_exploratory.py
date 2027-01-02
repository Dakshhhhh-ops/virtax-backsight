import json
import os
import shutil

from report import exploratory as X
from store.history import trial_dir


def _root(tmp_path):
    os.makedirs(tmp_path / "prereg")
    shutil.copy(os.path.join(X.ROOT, "prereg", "exploratory.yaml"), tmp_path / "prereg" / "exploratory.yaml")
    return str(tmp_path)


def _write(root, row, arm, rel, verdicts):
    d = trial_dir(os.path.join(root, "results", "exploratory"), row, arm, rel)
    os.makedirs(d, exist_ok=True)
    for i, v in enumerate(verdicts):
        with open(os.path.join(d, f"{100 + i}.verdict.json"), "w") as f:
            json.dump(v, f)


def _v(x=(), s1=(), harness=None):
    return {"harness_error": harness, "violations": [{"clause": c} for c in s1],
            "exploratory": [{"clause": c} for c in x]}


def test_bug_row_compares_its_releases_and_promise_row_gives_a_bound(tmp_path):
    root = _root(tmp_path)
    _write(root, "#3052", "CAL", "0.1.26", [_v(["I6d"])] * 3 + [_v(["I6d"], ["I1d"]), _v(harness="probe lost")])
    _write(root, "#3052", "F", "0.1.27", [_v()] * 4)
    _write(root, "#246", "A0", "0.1.29", [_v(), _v(["I6f"])])  # another clause is not the row's
    rows = {l.split("|")[1].strip(): l for l in X.build(root).splitlines() if l.startswith("| #")}
    assert "| 0.1.26: 4/4 | 0.1.27: 0/4 | 0.014 | I1d |" in rows["#3052"]
    assert "promise, no bug: 0/2 on 0.1.29 (rate at most 0.776)" in rows["#246"]


def test_a_row_with_no_trials_says_so(tmp_path):
    rows = {l.split("|")[1].strip(): l for l in X.build(_root(tmp_path)).splitlines() if l.startswith("| #")}
    assert "not run" in rows["#3052"] and "not run" in rows["#246"]
