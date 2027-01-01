"""Zeller's ddmin over a schedule (a list of steps: ops, faults, timing offsets).

`test(candidate) -> bool` says whether the candidate still reproduces. The result is 1-minimal:
removing any single step makes it stop reproducing. Order of steps is always preserved.
Results are cached per candidate, so each subset is replayed at most once.
"""


def ddmin(steps: list, test) -> list:
    cache = {}

    def check(idx):
        key = tuple(idx)
        if key not in cache:
            cache[key] = bool(test([steps[i] for i in idx]))
        return cache[key]

    cur = list(range(len(steps)))
    if not check(cur):
        raise ValueError("the full schedule does not reproduce; nothing to shrink")
    n = 2
    while len(cur) >= 2:
        size = len(cur) // n
        chunks = [cur[i * size:(i + 1) * size] if i < n - 1 else cur[i * size:] for i in range(n)]
        reduced = False
        for c in chunks:  # try a subset alone
            if check(c):
                cur, n, reduced = c, 2, True
                break
        if not reduced:
            for c in chunks:  # try the complement
                cs = set(c)
                comp = [i for i in cur if i not in cs]
                if comp and check(comp):
                    cur, n, reduced = comp, max(n - 1, 2), True
                    break
        if not reduced:
            if n >= len(cur):
                break
            n = min(len(cur), 2 * n)
    return [steps[i] for i in cur]
