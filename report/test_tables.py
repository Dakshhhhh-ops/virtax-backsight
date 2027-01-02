"""report.tables: both verdict forms are counted, and the README block never claims results it lacks."""
import json
import os
import shutil

import pytest

from matrix.seeds import read_seeds
from report import tables

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEEDS = read_seeds(os.path.join(ROOT, "prereg", "seeds.txt"))


def _root(tmp_path):
    os.makedirs(tmp_path / "prereg")
    for f in ("ground_truth.yaml", "s1_selection.yaml", "seeds.txt"):
        shutil.copy(os.path.join(ROOT, "prereg", f), tmp_path / "prereg")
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
    _verdict(root, "#2058", "CAL", "0.1.20", SEEDS[0], {"harness_error": None, "violations": [{"clause": "I6a"}]})
    _verdict(root, "#2058", "CAL", "0.1.20", SEEDS[1], {"harness_error": None, "violations": [{"clause": "I1b"}]})
    _verdict(root, "#2058", "CAL", "0.1.20", SEEDS[2], {"harness_error": "boom", "violations": [{"clause": "I6a"}]})
    _verdict(root, "#2058", "CAL", "0.1.20", SEEDS[3], {"violated": True, "void": False})
    c = tables.counts(root, "#2058", "CAL", "0.1.20", {"I6a"}, step="CAL")
    assert (c["x"], c["n"], c["complete"]) == (2, 3, False)
    out = tables.build(root)
    assert "| #2058 | I6a | 0.1.20 | 2/3 | in progress: 3 valid of 10 |" in out["calibration.md"]
    assert "Campaign trials recorded (valid, all arms): 3." in out[tables.README]


def test_fill_readme_replaces_only_between_markers():
    text = f"a\n{tables.BEGIN}\nold\n{tables.END}\nb\n"
    assert tables.fill_readme(text, "new\n") == f"a\n{tables.BEGIN}\nnew\n{tables.END}\nb\n"


def test_rebase_moves_only_relative_links():
    md = "[a](baseline.md) [b](https://x.org/y) [c](#k)"
    assert tables.rebase(md) == "[a](results/tables/baseline.md) [b](https://x.org/y) [c](#k)"


def _s1(root, rows=("#2058",)):
    with open(os.path.join(root, "prereg", "s1.yaml"), "w") as f:
        f.write(f"rows: {list(rows)}\nn: 50\n")


def _arm(root, arm, rel, seeds, hits, errors=()):
    for i, s in enumerate(seeds):
        _verdict(root, "#2058", arm, rel, s, {"harness_error": "driver crashed" if i in errors else None,
                                               "violations": [{"clause": "I6a"}] if i < hits else []})


def test_one_harness_error_is_topped_up_and_the_row_is_tested(tmp_path):
    """The reviewer's case: one harness error in a kept block of P. Seed line 50 replaces it, so P has 50 valid."""
    root = _root(tmp_path)
    _s1(root)
    _arm(root, "P", "0.1.20", SEEDS[:51], hits=31, errors=(7,))  # 30 hits among the 50 valid
    _arm(root, "F", "0.1.21", SEEDS[:50], hits=0)
    out = tables.build(root)["s1.md"]
    assert "| #2058 | I6a | 0.1.20 | 0.1.21 | 30/50 | 0/50 |" in out
    assert "| detected |" in out and "Headline: 1 of 1 selected rows detected" in out


def test_extra_valid_trials_past_n_are_not_counted(tmp_path):
    """Counted = the first 50 valid seeds in file order; a 51st valid trial (and its hit) is ignored."""
    root = _root(tmp_path)
    _s1(root)
    _arm(root, "P", "0.1.20", SEEDS[:51], hits=0)
    _verdict(root, "#2058", "P", "0.1.20", SEEDS[50], {"harness_error": None, "violations": [{"clause": "I6a"}]})
    _arm(root, "F", "0.1.21", SEEDS[:50], hits=0)
    assert "| #2058 | I6a | 0.1.20 | 0.1.21 | 0/50 | 0/50 | 1 |" in tables.build(root)["s1.md"]


def test_arm_that_runs_out_of_extra_seeds_is_incomplete_with_its_reason(tmp_path):
    root = _root(tmp_path)
    _s1(root)
    _arm(root, "P", "0.1.20", SEEDS[:100], hits=40, errors=tuple(range(51)))  # 51 errors: only 49 can be valid
    _arm(root, "F", "0.1.21", SEEDS[:50], hits=0)
    out = tables.build(root)["s1.md"]
    assert "P incomplete: 49/50 valid after all 50 extra seeds (51 non-valid trials); no test, p = 1 in Holm" in out
    assert "Headline: 0 of 1 selected rows detected" in out


def test_voided_block_trials_use_up_their_seeds(tmp_path):
    root = _root(tmp_path)
    _s1(root)
    void = os.path.join(root, "results", "raw", "void", "2058-P-0.1.20-b0-1")
    os.makedirs(void)
    for s in SEEDS[:10]:
        open(os.path.join(void, f"{s}.verdict.json"), "w").write('{"harness_error": "runner lost", "violations": []}')
    _arm(root, "P", "0.1.20", SEEDS[10:60], hits=20)
    _arm(root, "F", "0.1.21", SEEDS[:50], hits=0)
    assert "| #2058 | I6a | 0.1.20 | 0.1.21 | 20/50 | 0/50 |" in tables.build(root)["s1.md"]


def test_a_trial_outside_the_seed_window_is_refused(tmp_path):
    root = _root(tmp_path)
    _s1(root)
    _verdict(root, "#2058", "P", "0.1.20", 7, {"harness_error": None, "violations": []})
    with pytest.raises(SystemExit, match="outside the first 100 seeds"):
        tables.build(root)
