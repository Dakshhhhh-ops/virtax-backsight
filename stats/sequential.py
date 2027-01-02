"""Group-sequential stopping for a P/F campaign: how early a row could stop, with the false-positive rate still bounded.

Stage 1 runs arms in blocks of 10, so every block is a natural look. At look k (n_k valid trials per arm) the row is
declared detected when the one-sided Fisher p of the cumulative counts is below alpha_k, the k-th increment of an
alpha-spending function (Lan-DeMets O'Brien-Fleming type: alpha(t) = 2 - 2 Phi(z_{1-alpha/2} / sqrt(t)), t = n_k/N).
The increments sum to alpha, so by the union bound the chance of any false detection over all looks is at most
alpha, whatever the correlation between looks: conservative, and needs no joint distribution. Across m rows each row
gets alpha/m (Bonferroni, valid and simpler than Holm over sequential tests).

Used retrospectively on Stage 1 (report/sequential.py); the preregistered Stage 1 result is the fixed-n test.
"""
from math import sqrt
from statistics import NormalDist

from stats.fisher import fisher_greater

_N = NormalDist()


def obf_spent(t: float, alpha: float) -> float:
    """Alpha spent by information fraction t in (0, 1]; obf_spent(1, a) == a."""
    if t <= 0:
        return 0.0
    z = _N.inv_cdf(1 - alpha / 2)
    return min(alpha, 2 - 2 * _N.cdf(z / sqrt(min(t, 1.0))))


def increments(looks: list[int], n_max: int, alpha: float) -> list[float]:
    """alpha_k for each look (cumulative trials per arm), summing to at most alpha."""
    spent, out = 0.0, []
    for n in looks:
        s = obf_spent(n / n_max, alpha)
        out.append(max(0.0, s - spent))
        spent = s
    return out


def first_stop(p_hits: list[bool], f_hits: list[bool], block: int, n_max: int, alpha: float) -> dict:
    """Outcomes of one row's counted trials in run order (P and F); the first look whose p < alpha_k, or None."""
    looks = list(range(block, n_max + 1, block))
    rows = []
    for n, a_k in zip(looks, increments(looks, n_max, alpha)):
        if len(p_hits) < n or len(f_hits) < n:
            break
        x_p, x_f = sum(p_hits[:n]), sum(f_hits[:n])
        p = fisher_greater(x_p, n, x_f, n)
        rows.append({"n": n, "x_p": x_p, "x_f": x_f, "p": p, "alpha_k": a_k, "stop": p < a_k})
        if p < a_k:
            return {"stopped_at": n, "looks": rows}
    return {"stopped_at": None, "looks": rows}
