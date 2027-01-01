import random

import pytest

from shrink.ddmin import ddmin
from shrink.replay import reproduces, score, shrink


def core_replay(core, attempts_that_fire=None):
    """Synthetic virtax stand-in: the violation fires iff every core step is present (in order)
    and the replay attempt is in attempts_that_fire (None = every attempt)."""
    def replay(schedule, attempt):
        it = iter(schedule)
        present = all(any(s == c for s in it) for c in core)  # ordered subsequence
        return present and (attempts_that_fire is None or attempt in attempts_that_fire)
    return replay


@pytest.mark.parametrize("seed", range(25))
def test_exact_core_on_random_schedules(seed):
    rng = random.Random(seed)
    schedule = [f"op{i}" for i in range(rng.randint(20, 120))]
    core = sorted(rng.sample(schedule, rng.randint(1, 5)), key=schedule.index)
    out = shrink(core_replay(core), schedule)
    assert out["core"] == core
    assert out["k"] == 20 and out["n"] == 20


def test_flaky_core_r005_is_kept():
    # reproduces in exactly 1 of 20 replays (r = 0.05): the >= 1/20 rule keeps it and still finds the core
    schedule = ["create m1", "capture m1", "fault:restart storage", "plug disk", "start_from_point", "noise1", "noise2", "hibernate"]
    core = ["capture m1", "fault:restart storage", "start_from_point"]
    rep = core_replay(core, attempts_that_fire={19})
    assert reproduces(rep, core)
    out = shrink(rep, schedule)
    assert out["core"] == core
    assert (out["k"], out["n"]) == (1, 20)
    lo, hi = out["wilson95"]
    assert lo < 0.05 < hi and lo > 0


def test_zero_of_20_is_dropped():
    rep = core_replay(["a"], attempts_that_fire=set())
    assert not reproduces(rep, ["a", "b"])
    with pytest.raises(ValueError):
        shrink(rep, ["a", "b"])


def test_order_preserved_and_one_minimal():
    schedule = list("abcdefghij")
    core = ["c", "h"]
    got = ddmin(schedule, lambda cand: all(x in cand for x in core))
    assert got == core
    for i in range(len(got)):
        assert not all(x in got[:i] + got[i + 1:] for x in core)


def test_score_counts_exactly_n_replays():
    calls = []
    def rep(s, a):
        calls.append(a)
        return a % 4 == 0
    out = score(rep, ["x"])
    assert calls == list(range(20)) and out["k"] == 5
