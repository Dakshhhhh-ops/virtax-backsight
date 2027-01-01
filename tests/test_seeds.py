"""matrix/seeds.py: the seed-file parser and the preregistered top-up rule."""
import os

import pytest
import yaml

from matrix.seeds import read_seeds, top_up

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = list(range(100, 200))


def test_seed_file_parses_past_its_comment_header_and_matches_its_rule():
    import hashlib

    seeds = read_seeds(os.path.join(ROOT, "prereg", "seeds.txt"))
    assert len(seeds) == 1000
    assert all(s == int.from_bytes(hashlib.sha256(f"backsight-seed-{i}".encode()).digest()[:8], "big")
               for i, s in enumerate(seeds))


def test_parser_refuses_junk_and_repeats(tmp_path):
    p = tmp_path / "s.txt"
    p.write_text("# c\n1 2\n\n3x\n")
    with pytest.raises(ValueError, match="not a seed"):
        read_seeds(str(p))
    p.write_text("1\n2\n1\n")
    with pytest.raises(ValueError, match="repeated"):
        read_seeds(str(p))


def test_nothing_run_plans_the_first_n():
    t = top_up(S, 10, 10, {})
    assert t["next"] == S[:10] and not t["complete"] and not t["exhausted"]


def test_each_non_valid_trial_is_replaced_by_the_next_unused_seed():
    out = {s: True for s in S[:10]}
    out[S[3]] = False
    t = top_up(S, 10, 10, out)
    assert t["next"] == [S[10]] and t["valid"] == 9
    out[S[10]] = False  # the replacement fails too: the one after it
    assert top_up(S, 10, 10, out)["next"] == [S[11]]
    out[S[11]] = True
    t = top_up(S, 10, 10, out)
    assert t["complete"] and t["next"] == [] and t["counted"] == [s for s in S[:12] if s not in (S[3], S[10])]


def test_counted_is_the_first_n_valid_in_file_order():
    out = {s: True for s in S[:12]}
    assert top_up(S, 10, 10, out)["counted"] == S[:10]


def test_cap_reached_is_incomplete_with_a_reason():
    out = {s: (i >= 11) for i, s in enumerate(S[:20])}  # 11 failures: 9 valid at most
    t = top_up(S, 10, 10, out)
    assert t["exhausted"] and not t["complete"] and t["next"] == []
    assert t["reason"] == "incomplete: 9/10 valid after all 10 extra seeds (11 non-valid trials)"
    # known to be short before the window is used up: no point running the rest
    assert top_up(S, 10, 10, {s: False for s in S[:11]})["exhausted"]


def test_a_seed_outside_the_window_is_refused():
    with pytest.raises(ValueError, match="outside"):
        top_up(S, 10, 10, {S[20]: True})


def test_prereg_caps_are_what_the_tables_use():
    sel = yaml.safe_load(open(os.path.join(ROOT, "prereg", "s1_selection.yaml"), encoding="utf-8"))
    assert sel["top_up"]["extra_seeds_max"] == {"CAL": 10, "S1": 50}
    assert sel["top_up"]["code"] == "matrix/seeds.py top_up"
