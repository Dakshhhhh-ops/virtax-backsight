import pytest

from stats.fisher import fisher_greater
from stats.holm import holm
from stats.intervals import binom_sf, clopper_pearson, rule_of_three, wilson
from stats.power import holm_bars, k_min, min_n_for_quantile, min_q, p_any, power

try:
    import scipy.stats as scipy_stats
except ImportError:  # the fixtures below still run
    scipy_stats = None
needs_scipy = pytest.mark.skipif(scipy_stats is None, reason="scipy not installed")

CASES = [(x_p, n, x_f) for n in (20, 30, 50, 150) for x_p in (0, 1, 5, 7, 12) for x_f in (0, 1, 2) if x_p <= n]


# --- K2 fixtures (I2_r3 correctness_tests.stats_code) ---
def test_k2_p_any():
    assert p_any(0.02, 150) == pytest.approx(0.952, abs=5e-4)


def test_k2_fisher_5_vs_0_n150():
    assert fisher_greater(5, 150, 0, 150) == pytest.approx(0.030, abs=5e-4)
    assert fisher_greater(9, 150, 0, 150) == pytest.approx(0.0017, abs=5e-5)


def test_k2_p99_needs_299():
    assert min_n_for_quantile(0.99, 0.95) == 299
    assert 1 - 0.99 ** 298 < 0.95 <= 1 - 0.99 ** 299


# --- v4 power_analysis numbers ---
def test_v4_exact_p_values_n50():
    want = {4: 0.0587, 5: 0.0281, 6: 0.0133, 7: 0.0062, 8: 0.0029, 9: 0.0013}
    for x, p in want.items():
        assert fisher_greater(x, 50, 0, 50) == pytest.approx(p, abs=5e-5)


def test_v4_holm_bars_and_q():
    bars = holm_bars(4, 50)
    assert bars == [7, 6, 6, 5]
    assert min_q(50, 7, 0.80) == pytest.approx(0.176, abs=5e-4)
    assert min_q(50, 7, 0.95) == pytest.approx(0.223, abs=5e-4)
    assert [round(power(50, q, 7), 3) for q in (0.1, 0.2, 0.3)] == [0.23, 0.897, 0.998]


def test_v4_f_arm_hits():
    assert k_min(50, 0.0125, x_f=1) == 9 and k_min(50, 0.0125, x_f=2) == 11


def test_v4_corrections():
    assert k_min(20, 0.05) == 5
    assert fisher_greater(4, 200, 0, 200) == pytest.approx(0.0616, abs=5e-5)
    assert [round(power(n, 0.02, 5), 3) for n in (200, 300, 500)] == [0.371, 0.718, 0.972]
    assert holm_bars(10, 30)[0] == 8 and round(power(30, 0.2, 8), 2) == 0.24
    assert holm_bars(4, 30)[0] == 6 and round(power(30, 0.2, 6), 2) == 0.57


# --- Holm ---
def test_holm_step_down():
    out = holm({"a": 0.0062, "b": 0.0133, "c": 0.0281, "d": 0.2})
    assert [out[r]["reject"] for r in "abcd"] == [True, True, False, False]
    assert out["a"]["threshold"] == pytest.approx(0.0125)
    assert out["b"]["p_holm"] == pytest.approx(0.0399)
    assert out["d"]["p_holm"] == pytest.approx(0.2)


def test_holm_monotone_and_stops_at_first_failure():
    out = holm({"a": 0.001, "b": 0.03, "c": 0.031})  # step 2 needs < 0.025
    assert not out["b"]["reject"] and not out["c"]["reject"]  # c < 0.05 alone, but b failed first
    assert out["c"]["p_holm"] >= out["b"]["p_holm"]


# --- intervals ---
def test_rule_of_three():
    assert rule_of_three(200) == 0.015 and rule_of_three(50) == 0.06


def test_cp_zero_hits_matches_closed_form():
    assert clopper_pearson(0, 200)[1] == pytest.approx(1 - 0.025 ** (1 / 200), abs=1e-9)
    assert clopper_pearson(5, 5)[0] == pytest.approx(0.025 ** (1 / 5), abs=1e-9)


# --- against scipy ---
@needs_scipy
@pytest.mark.parametrize("x_p,n,x_f", CASES)
def test_fisher_vs_scipy(x_p, n, x_f):
    ref = scipy_stats.fisher_exact([[x_p, n - x_p], [x_f, n - x_f]], alternative="greater")[1]
    assert fisher_greater(x_p, n, x_f, n) == pytest.approx(ref, rel=1e-9, abs=1e-12)


@needs_scipy
@pytest.mark.parametrize("k,n", [(0, 20), (1, 20), (2, 100), (7, 50), (50, 50), (4, 200), (150, 300)])
def test_intervals_vs_scipy(k, n):
    r = scipy_stats.binomtest(k, n)
    w, e = r.proportion_ci(method="wilson"), r.proportion_ci(method="exact")
    assert wilson(k, n) == pytest.approx((w.low, w.high), abs=1e-9)
    assert clopper_pearson(k, n) == pytest.approx((e.low, e.high), abs=1e-8)


@needs_scipy
@pytest.mark.parametrize("k,n,q", [(7, 50, 0.176), (5, 200, 0.02), (0, 10, 0.5), (11, 10, 0.5)])
def test_binom_sf_vs_scipy(k, n, q):
    assert binom_sf(k, n, q) == pytest.approx(scipy_stats.binom.sf(k - 1, n, q), abs=1e-12)


def test_obf_spending_sums_to_alpha_and_is_tiny_early():
    from stats.sequential import increments, obf_spent
    inc = increments([10, 20, 30, 40, 50], 50, 0.0125)
    assert abs(sum(inc) - 0.0125) < 1e-12 and all(a >= 0 for a in inc)
    assert inc[0] < 1e-6 < inc[-1]  # O'Brien-Fleming: almost nothing spent at the first look
    assert obf_spent(1.0, 0.05) == 0.05 and obf_spent(0, 0.05) == 0.0


def test_first_stop_is_the_first_look_below_its_increment():
    from stats.sequential import first_stop
    res = first_stop([True] * 50, [False] * 50, 10, 50, 0.0125)
    assert res["stopped_at"] == 20 and [lk["stop"] for lk in res["looks"]] == [False, True]
    none = first_stop([True] * 47 + [False] * 3, [True] * 45 + [False] * 5, 10, 50, 0.0125)
    assert none["stopped_at"] is None and len(none["looks"]) == 5


def test_block_permutation_p_exact_values():
    from stats.permutation import block_perm_p, min_p
    assert block_perm_p([1.0] * 5, [0.0] * 5) == min_p(5, 5) == 1 / 252
    # 1987's P blocks (0, 1, 1, 0.1, 1) against five 0s: 6 of 252 relabellings reach the observed sum of 3.1
    assert block_perm_p([0.0, 1.0, 1.0, 0.1, 1.0], [0.0] * 5) == 6 / 252
    assert block_perm_p([0.5, 0.5], [0.5, 0.5]) == 1.0  # every relabelling ties
    assert block_perm_p([0.0], [1.0]) == 1.0 and block_perm_p([1.0], [0.0]) == 0.5
