"""stats/mannwhitney.py against hand-counted values, brute-force enumeration (ties included) and, if installed, scipy."""
import itertools
import math
import random

import pytest

from stats.mannwhitney import mannwhitney_greater, u_statistic


def brute(x, y):
    pool, m, u = x + y, len(x), u_statistic(x, y)
    hit = tot = 0
    for idx in itertools.combinations(range(len(pool)), m):
        rest = [pool[i] for i in range(len(pool)) if i not in idx]
        tot += 1
        hit += u_statistic([pool[i] for i in idx], rest) >= u
    return hit / tot


def test_known_values():
    assert mannwhitney_greater([4, 5, 6], [1, 2, 3]) == pytest.approx(1 / 20)  # the one most extreme of C(6,3)
    assert mannwhitney_greater([1, 2, 3], [4, 5, 6]) == 1.0
    # U = 10 for m = n = 4: 24 of the 70 splits have U >= 10 (counts of U 10..16: 7, 5, 5, 3, 2, 1, 1)
    assert mannwhitney_greater([2, 4, 6, 8], [1, 3, 5, 7]) == pytest.approx(24 / 70)
    assert mannwhitney_greater([1], [1]) == 1.0
    assert mannwhitney_greater([1, 1, 1], [1, 1]) == 1.0  # every value tied: U is always m*n/2


def test_ties_and_infinity_match_enumeration():
    r = random.Random(7)
    for _ in range(150):
        x = [r.choice([0, 1, 2, math.inf]) for _ in range(r.randint(1, 5))]
        y = [r.choice([0, 1, 2, math.inf]) for _ in range(r.randint(1, 5))]
        assert mannwhitney_greater(x, y) == pytest.approx(brute(x, y), abs=1e-12)
    for _ in range(50):  # no ties: the Gaussian-binomial path
        vals = r.sample(range(100), r.randint(2, 9))
        k = r.randint(1, len(vals) - 1)
        assert mannwhitney_greater(vals[:k], vals[k:]) == pytest.approx(brute(vals[:k], vals[k:]), abs=1e-12)


def test_refuses_empty_and_nan():
    with pytest.raises(ValueError):
        mannwhitney_greater([], [1])
    with pytest.raises(ValueError):
        mannwhitney_greater([math.nan], [1])


def test_matches_scipy_exact_without_ties():
    st = pytest.importorskip("scipy.stats")
    r = random.Random(3)
    for m, n in ((5, 7), (20, 20), (50, 50)):
        x = [r.random() + 0.05 for _ in range(m)]
        y = [r.random() for _ in range(n)]
        want = st.mannwhitneyu(x, y, alternative="greater", method="exact").pvalue
        assert mannwhitney_greater(x, y) == pytest.approx(want, rel=1e-9)
