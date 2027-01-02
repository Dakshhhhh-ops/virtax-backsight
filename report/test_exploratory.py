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


def _storehang_history(root, line, e, l, pz, asked_pz=True):
    """A storehang history with only what report.storehang reads: each probe's driver record and its restart's."""
    from matrix.seeds import read_seeds
    from store.history import history_path, write_history
    seed = read_seeds(os.path.join(root, "prereg", "seeds.txt"))[line]
    st = lambda t: "error:timeout" if t else "ok"  # noqa: E731
    recs = [{"src": "nemesis", "fault": "restart", "t_send": t, "trigger": {"on": "op_start", "op_id": k}}
            for k, t in (("o2", 12.0), ("o5", 60.0), ("o8", 110.0), ("c0", 150.0))]
    recs += [{"src": "driver", "op_id": "o3", "op": "pause", "t_req": 47.0, "status": "ok"},
             {"src": "driver", "op_id": "o4", "op": "hibernate", "t_req": 52.1, "status": st(l)},
             {"src": "driver", "op_id": "o6", "op": "capture", "t_req": 75.2,
              "status": st(pz) if asked_pz else "not_sent"},
             {"src": "driver", "op_id": "o8", "op": "hibernate", "t_req": 111.0, "status": st(e)}]
    write_history(history_path(os.path.join(root, "results", "exploratory"), "storehang", "CAL", "0.1.29", seed)
                  + ".gz", recs)


def test_storehang_counts_each_probes_timeouts_from_the_histories_and_judges_the_committed_prediction(tmp_path):
    from report import storehang
    root = _root(tmp_path)
    assert "| storehang | any | ops asked around storage restarts on 0.1.29: not run |" in X.build(root)
    assert storehang.build(root).endswith("Not run.\n")
    _write(root, "storehang", "CAL", "0.1.29", [_v(s1=["I6a"])] * 9 + [_v(harness="pull")])
    _write(root, "storehang", "CAL", "0.1.29", [_v(s1=["I6a"])], first=30)  # past n_per_arm (30): not counted
    assert storehang.build(root).endswith("9 valid trials; no history is local: not judged.\n")
    row = next(l for l in X.build(root).splitlines() if l.startswith("| storehang"))
    assert "9 valid trials; clauses that fired: `I6a` 9/9. Prediction and reading: [storehang.md](../../docs/storehang.md) |" in row
    for i in range(8):  # E 7 of 8, L 1, Pz 7 (one never asked), all histories but line 8's
        _storehang_history(root, i, e=i < 7, l=i == 0, pz=i < 7, asked_pz=i != 7)
    for i in range(10, 16):  # E 6 more, Pz 5 more
        _storehang_history(root, i, e=True, l=False, pz=i < 15)
    _write(root, "storehang", "CAL", "0.1.29", [_v(s1=["I6a"])] * 6, first=10)
    _storehang_history(root, 9, e=True, l=True, pz=True)  # the void trial's history: not counted
    _storehang_history(root, 30, e=True, l=True, pz=True)
    t = storehang.build(root)
    assert "14 valid trials judged from their histories (1 more valid, no local history)." in t
    assert "| E | hibernate E, paused since before a restart, ~1 s after it | 1.00 to 1.00 s | 13/14 |" in t
    assert "| L | hibernate L, running at a restart, paused ~35 s and asked ~40 s after it | 40.10 to 40.10 s | 1/14 |" in t
    assert "| Pz | capture Pz, paused since before a restart, ~15 s after it | 15.20 to 15.20 s | 12/14 |" in t
    assert ("E timed out in 13 (predicted: at least 13): held; L in 1 (predicted: at most 1): held; one-sided Fisher E "
            "against L p = 4.9e-06 (predicted: below 0.05): held; Pz in 12 (predicted: at least 13): failed.") in t
    assert "The prediction failed." in t
    assert ("Not predicted: the block-level p of E against L, exact permutation with the blocks of 10 as units: 0.17 "
            "(smallest possible with 2 and 2 blocks: 0.17).") in t  # blocks 0 (E 7/8, L 1/8) and 1 (E 6/6, L 0/6)
    assert "treats the E and L of one trial, and the trials of one block, as independent draws" in t


def test_storehang2_counts_r1_and_p40_and_judges_its_own_prediction(tmp_path):
    from matrix.seeds import read_seeds
    from report import storehang
    from store.history import history_path, write_history
    root = _root(tmp_path)
    assert "| storehang2 | any | ops asked around storage restarts, the other two cells on 0.1.29: not run |" in X.build(root)
    assert storehang.build(root, "storehang2").endswith("Not run.\n")
    seeds = read_seeds(os.path.join(root, "prereg", "seeds.txt"))
    st = lambda t: "error:timeout" if t else "ok"  # noqa: E731
    for block in range(3):
        _write(root, "storehang2", "CAL", "0.1.29", [_v(s1=["I6a"])] * 10, first=10 * block)
        for i in range(10 * block, 10 * block + 10):  # P40 times out in 9 of each block, R1 in 2 of each
            recs = [{"src": "nemesis", "fault": "restart", "t_send": t, "trigger": {"on": "op_start", "op_id": k}}
                    for k, t in (("o2", 20.0), ("o3", 60.0), ("c0", 150.0))]
            recs += [{"src": "driver", "op_id": "o2", "op": "hibernate", "t_req": 21.2, "status": st(i % 10 < 2)},
                     {"src": "driver", "op_id": "o4", "op": "hibernate", "t_req": 100.1, "status": st(i % 10 < 9)}]
            write_history(history_path(os.path.join(root, "results", "exploratory"), "storehang2", "CAL", "0.1.29",
                                       seeds[i]) + ".gz", recs)
    t = storehang.build(root, "storehang2")
    assert "30 valid trials judged from their histories." in t
    assert "| R1 | hibernate R1, running at a restart, ~1 s after it | 1.20 to 1.20 s | 6/30 |" in t
    assert "| P40 | hibernate P40, paused since before a restart, ~40 s after it | 40.10 to 40.10 s | 27/30 |" in t
    assert ("P40 timed out in 27 (predicted: at least 13): held; R1 in 6 (predicted: at most 5): failed; one-sided "
            "Fisher P40 against R1 p = 2.8e-08 (predicted: below 0.05): held.") in t
    assert "The prediction failed." in t
    assert "block-level p of P40 against R1, exact permutation with the blocks of 10 as units: 0.05 (smallest possible with 3 and 3 blocks: 0.05)" in t
