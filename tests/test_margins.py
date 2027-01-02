"""checker/margins.py: each metric on a hand-built history with a known value and one with no instance; and on model
histories and their mutants, a bounded metric is over its bound exactly when its clause fires."""
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checker  # noqa: E402
import reference_model as RM  # noqa: E402
from checker import margins as M  # noqa: E402
from checker._history import Index  # noqa: E402
from mutants import KILLING  # noqa: E402
from test_checker_unit import H, P  # noqa: E402

X = {"tau_frozen": 5.0}


def inst(fn, h, env=None):
    return fn(Index(h.recs, env or {}, {**P, **X}))


def test_i1b_error_against_epsilon_rt():
    h = H()
    h.settled(10.0)
    h.pr("clock", 11.0, mono=1, real=int(11.2e9), rtt=20_000_000)
    [(seen, allowed, scale)] = inst(M.i1b, h)
    assert seen == pytest.approx(0.2) and allowed == pytest.approx(0.06) and scale == allowed
    assert inst(M.i1b, H()) == []


def test_i1c_advance_across_a_pause():
    h = H()
    h.pr("clock", 1.04, seq=1, mono=1_000_000_000, real=0)
    h.op("pause", "m1", 1.05, 1.06)
    h.op("resume", "m1", 3.0, 3.01)
    h.pr("clock", 3.05, seq=2, mono=3_000_000_000, real=0)
    [(seen, allowed, _)] = inst(M.i1c, h)
    assert seen == pytest.approx(2.0) and allowed == pytest.approx(0.02 + 0.005 + 0.05)
    g = H()
    g.pr("clock", 1.04, seq=1, mono=1, real=0)
    g.pr("clock", 1.06, seq=2, mono=2, real=0)
    assert inst(M.i1c, g) == []


def test_i1d_lateness_against_epsilon_t():
    h = H()
    h.pr("timer", 1.0, t0=0, d=10_000_000, t1=12_000_000)
    assert inst(M.i1d, h) == [(pytest.approx(0.002), pytest.approx(0.005), pytest.approx(0.005))]
    assert inst(M.i1d, H()) == []


def test_i3c_records_lost():
    h = H()
    h.pr("disk_read", 1.0, prefix_end=3, m_s=5, valid=True)
    assert inst(M.i3c, h) == [(2, 0, None)]
    g = H()
    g.pr("disk_read", 1.0, prefix_end=3, valid=True)  # no m_s: I3c does not judge it
    assert inst(M.i3c, g) == []


def h_draws(s2, s3):
    h = H()
    for i, (m, ss) in enumerate((("m2", s2), ("m3", s3))):
        h.op("start_from_point", m, 1.0, 1.1, point="p1", args={"lineage": f"L{i}"})
        for k, s in enumerate(ss):
            h.pr("entropy_draw", 1.2 + 0.02 * k, m=m, L=f"L{i}", boot="b", seq=10 + k, mono=100 * k + i, sample=s)
    return h


def test_i5_shared_leading_draws_and_time_to_divergence():
    h = h_draws(["a", "b", "c"], ["a", "b", "d"])
    assert inst(M.i5_shared, h) == [(2, 0, None)]
    [(t, None_, _)] = inst(M.i5_diverge, h)
    assert t == pytest.approx(0.04) and None_ is None
    g = h_draws(["a", "b"], ["x", "y"])
    assert inst(M.i5_shared, g) == [(0, 0, None)] and inst(M.i5_diverge, g) == [(0.0, None, None)]
    assert inst(M.i5_shared, h_draws(["a"], [])) == []  # one copy drew: no pair


def test_i6a_time_to_ack_and_to_terminal_event():
    h = H()
    h.op("create", "m1", 1.0, 3.0)
    h.ev("m1", "running", 3.5)
    [(a, b, _)] = inst(M.i6a_ack, h)
    assert (a, b) == (pytest.approx(2.0), 30.0)
    [(a, b, _)] = inst(M.i6a_event, h)
    assert (a, b) == (pytest.approx(2.5), pytest.approx(4.0))
    g = H()
    g.op("create", "m1", 1.0, None, status="error:timeout")
    assert inst(M.i6a_ack, g)[0][0] == float("inf") and inst(M.i6a_event, g) == []


def test_i6d_running_silence():
    h = H()
    h.op("create", "m1", 0.0, 0.5)
    h.pr("heartbeat", 1.0, boot="b")
    h.pr("heartbeat", 20.0, boot="b")
    vals = inst(M.i6d, h)
    assert vals[0] == (pytest.approx(19.0), 5.0, 5.0)
    assert inst(M.i6d, H()) == []


def test_worst_is_the_largest_excess():
    assert M.worst([(1, 2, 2), (5, 10, 10), (3, 3, 3)]) == (3, 3, 3)
    assert M.worst([(4, None, None), (7, None, None)]) == (7, None, None)
    assert M.worst([]) is None


EXACT = {"I1b": M.i1b, "I1c": M.i1c, "I3c": M.i3c, "I6a": lambda ix: M.i6a_ack(ix) + M.i6a_event(ix), "I6d": M.i6d}


def _model_histories():
    p = RM.load_params()
    for seed in range(4):
        h, env = RM.full_history(seed, p) if seed % 2 else RM.random_history(seed, p)
        yield h, env
        rng = random.Random(seed)
        for fn, _clause in KILLING.values():
            m = fn(h, env, p, rng)
            if m is not None:
                yield m


def test_a_bounded_metric_is_over_exactly_when_its_clause_fires():
    p = {**RM.load_params(), **X}
    n = 0
    for h, env in _model_histories():
        fired = {v["clause"] for v in checker.check(h, env, p) + checker.check_exploratory(h, env, p, X)}
        ix = Index(h, env, p)
        for clause, fn in EXACT.items():
            assert any(seen > allowed for seen, allowed, _ in fn(ix)) == (clause in fired), clause
        if any(k > 0 for k, _, _ in M.i5_shared(ix)):
            assert "I5" in fired
        n += 1
    assert n > 20
