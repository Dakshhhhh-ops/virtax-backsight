"""report/reach.py and report/margins.py: counts read from the histories and the committed verdicts; a counted trial
without its history is refused unless --allow-missing, which prints and writes nothing."""
import gzip
import json
import os
import shutil

import pytest

from report import margins, reach
from report.tables import ROOT


def _trial(root, row, arm, rel, seed, recs, violations=(), history=True):
    d = os.path.join(root, "results", "raw", row, arm, rel)
    os.makedirs(d, exist_ok=True)
    if history:
        with gzip.open(os.path.join(d, f"{seed}.jsonl.gz"), "wt") as f:
            for i, r in enumerate(recs):
                f.write(json.dumps({"id": f"r{i}", **r}) + "\n")
        with open(os.path.join(d, f"{seed}.env.json"), "w") as f:
            json.dump({}, f)
    with open(os.path.join(d, f"{seed}.verdict.json"), "w") as f:
        json.dump({"harness_error": None, "violations": [{"clause": c} for c in violations]}, f)


def _op(op, m, t_req, t_ack, status="ok", **args):
    return {"src": "driver", "rt": t_ack, "op": op, "op_id": f"{op}{t_req}", "args": args, "t_req": t_req,
            "t_ack": t_ack, "status": status, "machine": m, "point": None}


def _stop(until_met, status):
    return [_op("create", "m1", 1.0, 2.0), _op("stop", "m1", 3.0, 33.0, status, force=True, until_met=until_met)]


@pytest.fixture
def root(tmp_path):
    shutil.copytree(os.path.join(ROOT, "prereg"), tmp_path / "prereg")
    (tmp_path / "prereg" / "s1.yaml").unlink(missing_ok=True)
    os.makedirs(tmp_path / "results" / "tables")
    return str(tmp_path)


def test_reach_counts_reached_trials_and_the_flagged_ones_among_them(root):
    _trial(root, "2726", "CAL", "0.1.24", 1, _stop(True, "error:timeout"), ["I6a"])  # reached, flagged
    _trial(root, "2726", "CAL", "0.1.24", 2, _stop(True, "ok"))                        # reached, silent
    _trial(root, "2726", "CAL", "0.1.24", 3, _stop(False, "ok"), ["I6a"])              # flagged, not reached
    line = next(x for x in reach.build(root).splitlines() if x.startswith("| #2726 | I6a"))
    assert line == "| #2726 | I6a | CAL | 0.1.24 | 3 | 2 | 1 | 1 | reached, flagged in 1 of 2 |"


def test_reach_reads_not_reached(root):
    _trial(root, "2726", "CAL", "0.1.24", 1, _stop(False, "ok"))
    assert "| #2726 | I6a | CAL | 0.1.24 | 1 | 0 | 0 | 0 | not reached |" in reach.build(root)


def test_a_missing_history_is_refused_and_allow_missing_writes_nothing(root, capsys):
    _trial(root, "2726", "CAL", "0.1.24", 1, _stop(True, "ok"))
    _trial(root, "2726", "CAL", "0.1.24", 2, [], history=False)
    with pytest.raises(SystemExit, match="no history"):
        reach.build(root)
    assert reach.main(["--root", root, "--allow-missing"]) == 0
    assert "Not judged: 1 valid trials" in capsys.readouterr().out
    assert os.listdir(os.path.join(root, "results", "tables")) == []


def _s1(root):
    with open(os.path.join(root, "prereg", "s1.yaml"), "w") as f:
        f.write("rows: ['#2051']\nn: 50\n")


def _acks(latencies):
    return [_op("create", f"m{i}", 1.0, 1.0 + s) for i, s in enumerate(latencies)]


def test_margins_per_arm_distribution_and_mann_whitney(root):
    _s1(root)
    for seed, s in enumerate((29.5, 40.0, 28.0)):
        _trial(root, "2051", "P", "0.1.20", seed, _acks([1.0, s]))
    for seed, s in enumerate((1.0, 2.0, 3.0)):
        _trial(root, "2051", "F", "0.1.22", seed, _acks([s]))
    line = next(x for x in margins.build(root).splitlines() if x.startswith("| #2051 | I6a time to ack"))
    # P excesses -0.5, 10, -2 (two near misses within 3 s of the 30 s bound, one over); F -29, -28, -27; p = 1/C(6,3)
    assert line == "| #2051 | I6a time to ack | s | 3 | -2 / -0.5 / 10 | 2 | 1 | 3 | -29 / -28 / -27 | 0 | 0 | 0.05 |"


def test_margins_refuses_a_missing_stage1_history(root):
    _s1(root)
    _trial(root, "2051", "P", "0.1.20", 1, [], history=False)
    with pytest.raises(SystemExit, match="no history"):
        margins.build(root)
    assert "Not judged: 1 valid trials" in margins.build(root, allow_missing=True)


def test_samples_mode_reads_the_committed_samples():
    text = reach.build(ROOT, samples=os.path.join(ROOT, "results", "samples"))
    assert "| #2051 | I6a | P | 0.1.20 | 1 | 1 | 1 | 0 | reached, flagged in 1 of 1 |" in text
