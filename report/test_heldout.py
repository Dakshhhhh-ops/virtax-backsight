import json
import os
import shutil

from matrix.seeds import read_seeds
from report import heldout as H
from store.history import trial_dir


def _root(tmp_path):
    os.makedirs(tmp_path / "prereg")
    for f in ("ground_truth.yaml", "seeds.txt"):
        shutil.copy(os.path.join(H.ROOT, "prereg", f), tmp_path / "prereg" / f)
    return str(tmp_path)


def _write(root, row, rel, seeds, violations=lambda s: []):
    d = trial_dir(os.path.join(root, "results", "heldout"), row, "F", rel)
    os.makedirs(d, exist_ok=True)
    for s in seeds:
        with open(os.path.join(d, f"{s}.verdict.json"), "w") as f:
            json.dump({"harness_error": None, "violations": [{"clause": c} for c in violations(s)]}, f)


def test_heldout_table_scores_each_run_against_the_prediction(tmp_path):
    root = _root(tmp_path)
    seeds = read_seeds(os.path.join(root, "prereg", "seeds.txt"))[:H.SEEDS]
    _write(root, "#2051", "0.1.23", seeds)  # held: 0 of 20
    _write(root, "#2051", "0.1.29", seeds, lambda s: ["I6a", "I1b"] if s == seeds[3] else [])  # own clause once
    _write(root, "#1987", "0.1.23", seeds[:18], lambda s: ["I1b"] if s == seeds[0] else [])  # 2 missing, other clause
    text = H.build(root)
    row = {l.split("|")[4].strip() + l.split("|")[1].strip(): l for l in text.splitlines() if l.startswith("| #")}
    assert "| 20/20 | 0/20 | 0.139 | none | held |" in row["0.1.23#2051"]
    assert "| 1/20 |" in row["0.1.29#2051"] and "**failed**" in row["0.1.29#2051"]
    assert f"{seeds[3]}: I1b" in row["0.1.29#2051"]
    assert "| 18/20 | 0/18 |" in row["0.1.23#1987"] and f"{seeds[0]}: I1b" in row["0.1.23#1987"]
    assert "incomplete, 0 so far" in row["0.1.23#1987"]
    assert "not run |" in row["0.1.29#1987"] and "not run |" in row["0.1.29#2447"]
    assert f"2 of the first {H.SEEDS} seeds have no verdict" in text
    assert text.rstrip().endswith("1 of 2 finished runs held the prediction, 1 did not; 3 not finished.")


def test_a_void_trial_is_not_valid(tmp_path):
    root = _root(tmp_path)
    seeds = read_seeds(os.path.join(root, "prereg", "seeds.txt"))[:H.SEEDS]
    _write(root, "#2447", "0.1.29", seeds)
    d = trial_dir(os.path.join(root, "results", "heldout"), "#2447", "F", "0.1.29")
    with open(os.path.join(d, f"{seeds[5]}.verdict.json"), "w") as f:
        json.dump({"harness_error": "probe lost", "violations": [{"clause": "I1c"}]}, f)
    line = next(l for l in H.build(root).splitlines() if l.startswith("| #2447"))
    assert "| 19/20 | 0/19 |" in line and "held" in line
