"""report/baseline.py: a trial's API outcome is read from its driver records, the bug's from its committed verdict."""
import gzip
import json
import os
import shutil

import pytest

from report import baseline
from report.tables import ROOT


def _trial(root, seed, statuses, violated, harness_error=None, history=True):
    d = os.path.join(root, "results", "raw", "2980", "CAL", "0.1.26")
    os.makedirs(d, exist_ok=True)
    if history:
        with gzip.open(os.path.join(d, f"{seed}.jsonl.gz"), "wt") as f:
            for i, s in enumerate(statuses):
                f.write(json.dumps({"src": "driver", "op": "fork", "op_id": f"o{i}", "status": s, "rt": i, "id": f"r{i}"}) + "\n")
    with open(os.path.join(d, f"{seed}.verdict.json"), "w") as f:
        json.dump({"harness_error": harness_error, "violations": [{"clause": "I5"}] if violated else []}, f)


@pytest.fixture
def root(tmp_path):
    shutil.copytree(os.path.join(ROOT, "prereg"), tmp_path / "prereg")
    (tmp_path / "prereg" / "s1.yaml").unlink(missing_ok=True)
    os.makedirs(tmp_path / "results" / "tables")
    return str(tmp_path)


def test_silent_means_flagged_while_every_api_answer_was_ok(root):
    _trial(root, 1, ["ok", "ok"], True)                 # silent
    _trial(root, 2, ["ok", "error:timeout"], True)      # flagged, API saw an error
    _trial(root, 3, ["ok", "not_sent"], False)          # API error only
    _trial(root, 4, ["ok"], True, harness_error="boom")  # not valid: not counted
    line = next(l for l in baseline.build(root).splitlines() if l.startswith("| #2980"))
    assert line == "| #2980 | I5 | CAL | 0.1.26 | 3 | 2 | 2 | 1 |"


def test_a_valid_trial_without_its_history_is_refused(root):
    _trial(root, 1, ["ok"], True, history=False)
    with pytest.raises(SystemExit, match="no history"):
        baseline.build(root)


def test_a_row_whose_fixed_release_fires_too_is_also_left_out_of_the_silent_count(root):
    _trial(root, 1, ["ok"], True)
    _trial(root, 2, ["ok"], True)
    _trial(root, 3, ["ok"], False)
    _trial(root, 4, ["ok"], True)
    _trial(root, 5, ["ok"], False)
    with open(os.path.join(root, "prereg", "s1.yaml"), "w") as f:
        f.write("rows: ['#2980']\nn: 50\n")
    for d in ("P/0.1.26", "F/0.1.27"):
        src = os.path.join(root, "results", "raw", "2980", "CAL", "0.1.26")
        shutil.copytree(src, os.path.join(root, "results", "raw", "2980", *d.split("/")))
    last = baseline.build(root).splitlines()[-1]
    assert "Without #2980, whose fixed release fires too: 0 of 0 flagged trials silent." in last


def test_a_bug_is_silent_only_if_every_flagged_trial_on_all_its_bug_arms_was_silent(root):
    _trial(root, 1, ["ok"], True)  # calibration: all silent
    _trial(root, 2, ["ok"], True)
    with open(os.path.join(root, "prereg", "s1.yaml"), "w") as f:
        f.write("rows: ['#2980']\nn: 50\n")
    p = os.path.join(root, "results", "raw", "2980", "P", "0.1.26")
    shutil.copytree(os.path.join(root, "results", "raw", "2980", "CAL", "0.1.26"), p)
    _trial(root, 3, ["ok", "error:timeout"], True)  # lands in CAL: one flagged trial the API saw
    assert "for 0 of the 1 bugs flagged, every flagged trial was silent." in baseline.build(root)
    os.remove(os.path.join(root, "results", "raw", "2980", "CAL", "0.1.26", "3.verdict.json"))
    assert "for 1 of the 1 bugs flagged, every flagged trial was silent." in baseline.build(root)


def test_exploratory_rows_count_their_own_clause_within_the_committed_window(root):
    from matrix.seeds import read_seeds
    seeds = read_seeds(os.path.join(root, "prereg", "seeds.txt"))
    d = os.path.join(root, "results", "exploratory", "2869", "P", "0.1.25")
    os.makedirs(d)

    def trial(seed, statuses, clause):
        with gzip.open(os.path.join(d, f"{seed}.jsonl.gz"), "wt") as f:
            for i, s in enumerate(statuses):
                f.write(json.dumps({"src": "driver", "op": "resize", "op_id": f"o{i}", "status": s, "rt": i, "id": f"r{i}"}) + "\n")
        with open(os.path.join(d, f"{seed}.verdict.json"), "w") as f:
            json.dump({"harness_error": None, "violations": [],
                       "exploratory": {"violations": [{"clause": clause}] if clause else []}}, f)
    trial(seeds[0], ["ok"], "I6g")             # silent
    trial(seeds[1], ["error:timeout"], "I6g")  # flagged, API saw it
    trial(seeds[2], ["ok"], None)
    trial(seeds[30], ["ok"], "I6g")            # past n_per_arm (30): not counted
    assert baseline.exploratory_rows(root) == ["| #2869 | I6g | P | 0.1.25 | 3 | 1 | 2 | 1 |"]
