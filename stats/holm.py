"""Holm-Bonferroni step-down over exactly the rows the caller passes.

report/tables.py passes every committed S1 row (prereg/s1.yaml), finished or not: a row that did not finish enters
with p = 1, so m stays as committed and the other rows can only get harder to reject (docs/method.md section 5).
Holm is never run over only the rows that happened to finish."""


def holm(pvals: dict, alpha: float = 0.05) -> dict:
    """pvals: {row: raw p}. Returns {row: {"p": raw, "p_holm": adjusted, "threshold": alpha/(m-i), "reject": bool}}.

    Adjusted p_(i) = max_{j<=i} min(1, (m-j) * p_(j)); rejection stops at the first failure.
    Ties in p are broken by row name so the output is deterministic.
    """
    m = len(pvals)
    order = sorted(pvals, key=lambda r: (pvals[r], str(r)))
    out, running, still = {}, 0.0, True
    for i, row in enumerate(order):
        p = pvals[row]
        running = max(running, min(1.0, (m - i) * p))
        thr = alpha / (m - i)
        still = still and p < thr
        out[row] = {"p": p, "p_holm": running, "threshold": thr, "reject": still}
    return out
