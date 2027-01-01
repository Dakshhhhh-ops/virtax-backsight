"""Replay interface for shrinking. Shrinking is never a detection test (K2): detection is decided
by the pure checker on the recorded history; this only reduces a violating schedule to a core.

`replay(schedule, attempt) -> bool` is supplied by the caller: it runs `schedule` on a fresh
machine set (attempt = 0..19 picks the replay's sub-seed) and returns True if the checker flags
the row's pre-registered clause. It is injected so the logic here is testable without virtax.
"""
from shrink.ddmin import ddmin
from stats.intervals import wilson

MAX_REPLAYS = 20


def reproduces(replay, schedule, max_replays: int = MAX_REPLAYS, need: int = 1) -> bool:
    """Keep rule: a candidate is kept if it reproduces in >= need of max_replays replays (default >= 1 of 20).
    Replays stop as soon as the outcome is decided, either way; allowed because this is not a test."""
    if not 1 <= need <= max_replays:
        raise ValueError(f"need must be in 1..{max_replays}, got {need}")
    hits = 0
    for a in range(max_replays):
        hits += bool(replay(schedule, a))
        if hits >= need:
            return True
        if hits + max_replays - a - 1 < need:
            return False
    return False


def score(replay, core, n: int = MAX_REPLAYS) -> dict:
    """Replay the final core exactly n times; report k/n with a Wilson 95% CI."""
    k = sum(1 for a in range(n) if replay(core, a))
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "wilson95": [lo, hi]}


def shrink(replay, schedule) -> dict:
    core = ddmin(list(schedule), lambda cand: reproduces(replay, cand))
    return {"core": core, "original_len": len(schedule), "core_len": len(core), **score(replay, core)}
