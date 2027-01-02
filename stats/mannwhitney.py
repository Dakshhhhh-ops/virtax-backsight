"""One-sided exact Mann-Whitney test: do the P arm's values tend to be larger than the F arm's?

U = #{(x, y): x > y} + #{(x, y): x == y} / 2 over x in P, y in F. The p-value is P(U >= u) under the permutation
distribution: every way of choosing which len(x) of the pooled values are P's is equally likely, ties kept as they are
(the exact conditional distribution, so it is exact with ties too). Counted with integer arithmetic over the groups of
tied values, so no scipy is needed; with no ties it equals scipy.stats.mannwhitneyu(x, y, alternative="greater",
method="exact") and is counted from the Gaussian binomial coefficient (fast). With ties the count runs over the groups
of tied values, about (len(x) + len(y))**4 / 12 steps when nearly all values are distinct (seconds at 50 per arm).
Values may be +inf (an op never acked); NaN is refused.
"""
from collections import Counter
from fractions import Fraction
from math import comb, isnan


def u_statistic(x, y) -> float:
    return sum((a > b) + (a == b) / 2 for a in x for b in y)


def mannwhitney_greater(x, y) -> float:
    """P(U >= U_observed) for U of x over y, exact under the permutation null."""
    x, y = list(x), list(y)
    if not x or not y:
        raise ValueError("both samples need at least one value")
    if any(isnan(v) for v in x + y):
        raise ValueError("NaN has no rank")
    m, n = len(x), len(y)
    u2_obs = round(2 * u_statistic(x, y))
    groups = [t for _, t in sorted(Counter(x + y).items())]
    if len(groups) == m + n:  # no ties: the counts of U are the coefficients of the Gaussian binomial [m+n, m]_q
        return float(Fraction(sum(_gaussian(m, n)[(u2_obs + 1) // 2:]), comb(m + n, m)))
    # ways[k] = {2U so far: number of ways to have put k of the values seen so far in P}
    ways, before = [{0: 1}] + [{} for _ in range(m)], 0
    for t in groups:
        new = [{} for _ in range(m + 1)]
        for k in range(min(m, before) + 1):
            for u2, w in ways[k].items():
                for c in range(min(t, m - k) + 1):
                    # c of this group go to P: each beats the F values below it, ties with the group's F values
                    v = u2 + 2 * c * (before - k) + c * (t - c)
                    row = new[k + c]
                    row[v] = row.get(v, 0) + w * comb(t, c)
        ways, before = new, before + t
    tail = sum(w for v, w in ways[m].items() if v >= u2_obs)
    return float(Fraction(tail, comb(m + n, m)))


def _gaussian(m, n):
    """Coefficients c[u] of prod_{i=1..m} (1 - q^(n+i)) / (1 - q^i): c[u] = number of ways to pick m of m + n distinct
    values with U = u."""
    c = [1] + [0] * (m * n)
    for i in range(1, m + 1):
        for j in range(len(c) - 1, n + i - 1, -1):  # times (1 - q^(n+i))
            c[j] -= c[j - n - i]
        for j in range(i, len(c)):  # divided by (1 - q^i)
            c[j] += c[j - i]
    return c
