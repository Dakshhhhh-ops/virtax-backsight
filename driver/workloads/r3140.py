"""#3140 (P 0.1.28 / F 0.1.29, I4c): from the moment a stop or hibernate is asked, placement no longer counts the
machine's memory though it still runs, so a second machine is placed on a worker that cannot give both.
Trigger from the issue: machine a with most of a worker's memory and a command that does not end on the stop
signal (WINCH is ignored by default), stop with a long grace, then create b with the same memory on that worker.

The 300 s stop is asked without waiting: it legitimately cannot end inside B (its grace is longer), so the driver
does not wait for it and the forced stop a few seconds later ends it; I6a judges it by its bound B + grace and lets
the overtaking forced stop settle it (checker/i6_settle.py). Known limit (prereg/ground_truth.yaml known_limit): on
P, b is placed and both run; on F, b is refused. The stopping machine runs legitimately on both arms and its phase
is reported correctly, so I4c cannot tell P from F; this row is expected not to be detected."""

ROW, CLAUSE, P, F = "3140", "I4c", "0.1.28", "0.1.29"


def build(rng, pm):
    mem = "worker_fraction:0.6"
    pm.apply("create", memory=mem, stop_signal="WINCH")  # virtax names signals without SIG (cluster/src/apply.rs a_signal, v0.1.28)
    pm.apply("stop", "m0", grace_s=300, wait=False, after_s=round(rng.uniform(2, 4), 3))
    pm.apply("create", memory=mem, on="same_as:m0", after_s=round(rng.uniform(0.5, 2), 3))
    pm.apply("stop", "m0", force=True, after_s=round(rng.uniform(5, 10), 3))
    pm.apply("stop", "m1", force=True)
    return []
