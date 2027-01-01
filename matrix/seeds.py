"""prereg/seeds.txt and the preregistered top-up rule (prereg/s1_selection.yaml `top_up`, docs/method.md section 4).

read_seeds(path) is the one parser of the seed file (matrix/runner.py, matrix/plan.py and report/tables.py use it).

top_up(seeds, n, extra_max, outcome) is the rule that turns the trials run so far for one (row, arm, release) into
the trials that count and the seeds to run next. Pure: no I/O, no clock.

  - The arm's seed window is the first n + extra_max seeds of the file, in file order.
  - A trial is valid when it has a verdict without a harness error and was not voided. Every seed that was run,
    valid or not (harness error, void, no verdict), is used up: it is never run again for this arm.
  - The trials that count are the first n valid seeds in window order. Extra valid trials past n (a block that ran
    while an earlier one was still out) are ignored by that same order, never chosen.
  - While fewer than n are valid, the next seeds to run are the first (n - valid) unused seeds of the window, in
    order, so P and F replace a failed trial with the same next seed line.
  - When the unused seeds cannot make up the shortfall the arm is exhausted: it is reported as incomplete, with the
    reason, and no test is run on it.
"""
from __future__ import annotations


def read_seeds(path: str) -> list[int]:
    """Seeds in file order. Whole-line comments (#...) and blank lines are skipped; anything else must be an
    unsigned integer, one or more per line."""
    out = []
    with open(path, encoding="utf-8") as f:
        for no, line in enumerate(f, 1):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            for tok in s.split():
                if not tok.isdigit():
                    raise ValueError(f"{path}:{no}: not a seed: {tok!r}")
                out.append(int(tok))
    if len(set(out)) != len(out):
        raise ValueError(f"{path}: a seed is repeated, so a seed would not name one trial")
    return out


def top_up(seeds: list[int], n: int, extra_max: int, outcome: dict[int, bool]) -> dict:
    """outcome: {seed: valid} for every seed already run for this (row, arm, release), voided ones included.

    Returns {"counted": [seed...], "valid": int, "next": [seed...], "used": int, "complete": bool,
             "exhausted": bool, "reason": str | None}.
    Raises ValueError for a seed outside the window (it would be counted without having been planned)."""
    if n < 1 or extra_max < 0:
        raise ValueError(f"need n >= 1 and extra_max >= 0, got {n}, {extra_max}")
    window = seeds[:n + extra_max]
    if len(window) < n + extra_max:
        raise ValueError(f"the seed file has {len(seeds)} seeds, the window needs {n + extra_max}")
    stray = sorted(set(outcome) - set(window))
    if stray:
        raise ValueError(f"seeds {stray} are outside the first {n + extra_max} seeds: not planned by the top-up rule")
    valid = [s for s in window if outcome.get(s) is True]
    counted = valid[:n]
    short = n - len(counted)
    unused = [s for s in window if s not in outcome]
    exhausted = short > len(unused)
    reason = None
    if exhausted:
        reason = (f"incomplete: {len(counted)}/{n} valid after all {extra_max} extra seeds "
                  f"({len(outcome) - len(valid)} non-valid trials)")
    return {"counted": counted, "valid": len(counted), "next": [] if exhausted else unused[:short],
            "used": len(outcome), "complete": short == 0, "exhausted": exhausted, "reason": reason}
