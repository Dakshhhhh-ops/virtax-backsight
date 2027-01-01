"""One-sided Fisher exact test: is the P arm's hit rate greater than the F arm's?

Exact hypergeometric tail with integer arithmetic, so no scipy is needed at run time.
Matches scipy.stats.fisher_exact([[x_p, n_p - x_p], [x_f, n_f - x_f]], alternative="greater").
"""
from fractions import Fraction
from math import comb


def fisher_greater(x_p: int, n_p: int, x_f: int, n_f: int) -> float:
    """P(X >= x_p) where X ~ Hypergeometric(total n_p + n_f, successes x_p + x_f, draws n_p)."""
    if not (0 <= x_p <= n_p and 0 <= x_f <= n_f and n_p > 0 and n_f > 0):
        raise ValueError(f"bad counts: x_p={x_p} n_p={n_p} x_f={x_f} n_f={n_f}")
    k = x_p + x_f
    hi = min(k, n_p)
    tail = sum(comb(n_p, i) * comb(n_f, k - i) for i in range(x_p, hi + 1))
    return float(Fraction(tail, comb(n_p + n_f, k)))
