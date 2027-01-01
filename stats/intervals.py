"""Binomial intervals: Wilson score and Clopper-Pearson (exact), plus the rule of three."""
from math import exp, lgamma, log, sqrt

Z95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z95) -> tuple:
    if n <= 0 or not 0 <= k <= n:
        raise ValueError(f"bad counts k={k} n={n}")
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))


def _logpmf(i, n, q):
    return lgamma(n + 1) - lgamma(i + 1) - lgamma(n - i + 1) + i * log(q) + (n - i) * log(1 - q)


def binom_sf(k: int, n: int, q: float) -> float:
    """P(X >= k), X ~ Bin(n, q)."""
    if k <= 0:
        return 1.0
    if k > n or q <= 0:
        return 0.0
    if q >= 1:
        return 1.0
    return min(1.0, sum(exp(_logpmf(i, n, q)) for i in range(k, n + 1)))


def _solve(f, target):
    # f increasing in q on (0,1); bisection to 1e-12
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if f(mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def clopper_pearson(k: int, n: int, conf: float = 0.95) -> tuple:
    if n <= 0 or not 0 <= k <= n:
        raise ValueError(f"bad counts k={k} n={n}")
    a = (1 - conf) / 2
    lower = 0.0 if k == 0 else _solve(lambda q: binom_sf(k, n, q), a)
    # upper: P(X <= k; q) = a, i.e. P(X >= k+1; q) = 1 - a
    upper = 1.0 if k == n else _solve(lambda q: binom_sf(k + 1, n, q), 1 - a)
    return (lower, upper)


def rule_of_three(n: int) -> float:
    """95% upper bound on a per-trial rate after 0 hits in n trials."""
    return 3.0 / n
