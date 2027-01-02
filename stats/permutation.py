"""Exact permutation test with the block, not the trial, as the unit.

Trials of one block run one after another on one runner install, and state can carry from one to the next (a trial
that leaves the pool full makes the rest of its block fail their creates), so a block's trials are not independent
draws. Treating blocks as exchangeable under H0 (the release does not change the rate) needs no such assumption.
"""
from itertools import combinations


def block_perm_p(p_blocks: list[float], f_blocks: list[float]) -> float:
    """One-sided exact p: the share of all ways to label len(p_blocks) of the pooled blocks "P" whose P sum is at
    least the observed one. Each entry is a block's statistic (here its flagged share of valid trials)."""
    if not p_blocks or not f_blocks:
        raise ValueError("each arm needs at least one block")
    pooled = list(p_blocks) + list(f_blocks)
    obs = sum(p_blocks)
    eps = 1e-12 * max(1.0, abs(obs))  # float sums of shares: a tie must count as a tie
    total = hits = 0
    for idx in combinations(range(len(pooled)), len(p_blocks)):
        total += 1
        hits += sum(pooled[i] for i in idx) >= obs - eps
    return hits / total


def min_p(n_p: int, n_f: int) -> float:
    """The smallest p block_perm_p can give with these block counts: 1 / C(n_p + n_f, n_p)."""
    from math import comb
    return 1 / comb(n_p + n_f, n_p)
