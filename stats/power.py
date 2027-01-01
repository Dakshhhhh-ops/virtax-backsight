"""Power analysis from final_idea_v4.json, recomputed with the exact one-sided Fisher test.

python -m stats.power   prints the S1 design numbers (Holm bars 7/6/6/5 of 50, q80 ~ 0.176, q95 ~ 0.223).
"""
from math import ceil, log

from stats.fisher import fisher_greater
from stats.intervals import binom_sf


def k_min(n: int, alpha: float, x_f: int = 0) -> int:
    """Smallest x_P (of n) whose one-sided Fisher p vs x_f/n is below alpha; None if none is."""
    for x in range(n + 1):
        if fisher_greater(x, n, x_f, n) < alpha:
            return x
    return None


def holm_bars(m: int, n: int, alpha: float = 0.05, x_f: int = 0) -> list:
    """x_P needed at each Holm step: thresholds alpha/m, alpha/(m-1), ..., alpha."""
    return [k_min(n, alpha / (m - i), x_f) for i in range(m)]


def power(n: int, q: float, kmin: int) -> float:
    """P(Bin(n, q) >= kmin), assuming the F arm has 0 hits."""
    return binom_sf(kmin, n, q)


def min_q(n: int, kmin: int, target: float) -> float:
    """Smallest per-trial rate q giving power >= target at bar kmin."""
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if power(n, mid, kmin) < target else (lo, mid)
    return hi


def p_any(q: float, n: int) -> float:
    """Chance of at least one hit in n trials at rate q (K2: 1-0.98^150 = 0.952)."""
    return 1 - (1 - q) ** n


def min_n_for_quantile(p: float = 0.99, conf: float = 0.95) -> int:
    """Smallest n where the sample max is a distribution-free conf upper bound for the p-quantile: 1-p^n >= conf."""
    n = ceil(log(1 - conf) / log(p))
    return n if 1 - p ** n >= conf else n + 1


if __name__ == "__main__":
    bars = holm_bars(4, 50)
    print("S1 m=4 n=50 Holm bars:", bars)
    print("q for 80% power:", round(min_q(50, bars[0], 0.80), 3), " 95%:", round(min_q(50, bars[0], 0.95), 3))
    print("x_F=1 first bar:", k_min(50, 0.0125, 1), " x_F=2:", k_min(50, 0.0125, 2))
    print("p99 needs n >=", min_n_for_quantile())
