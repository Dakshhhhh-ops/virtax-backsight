"""report.tables: both verdict forms are counted, and the README block never claims results it lacks."""
import json
import os
import shutil

from report import tables

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _root(tmp_path):
    os.makedirs(tmp_path / "prereg")
    shutil.copy(os.path.join(ROOT, "prereg", "ground_truth.yaml"), tmp_path / "prereg")
    return str(tmp_path)


def _verdict(root, row, arm, rel, seed, v):
    d = tables.trial_dir(os.path.join(root, "results", "raw"), row, arm, rel)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{seed}.verdict.json"), "w") as f:
        json.dump(v, f)


def test_empty_results_say_so(tmp_path):
    root = _root(tmp_path)
    block = tables.build(root)[tables.README]
    assert "No campaign results yet" in block
    assert "not committed yet" in block


def test_runner_verdicts_count_only_the_rows_clause(tmp_path):
    root = _root(tmp_path)
    _verdict(root, "#2058", "CAL", "0.1.20", 1, {"harness_error": None, "violations": [{"clause": "I6a"}]})
    _verdict(root, "#2058", "CAL", "0.1.20", 2, {"harness_error": None, "violations": [{"clause": "I1b"}]})
    _verdict(root, "#2058", "CAL", "0.1.20", 3, {"harness_error": "boom", "violations": [{"clause": "I6a"}]})
    _verdict(root, "#2058", "CAL", "0.1.20", 4, {"violated": True, "void": False})
    assert tables.counts(root, "#2058", "CAL", "0.1.20", {"I6a"}) == (2, 3)
    out = tables.build(root)
    assert "| #2058 | I6a | 0.1.20 | 2/3 | eligible |" in out["calibration.md"]
    assert "Campaign trials recorded (valid, all arms): 3." in out[tables.README]


def test_fill_readme_replaces_only_between_markers():
    text = f"a\n{tables.BEGIN}\nold\n{tables.END}\nb\n"
    assert tables.fill_readme(text, "new\n") == f"a\n{tables.BEGIN}\nnew\n{tables.END}\nb\n"
