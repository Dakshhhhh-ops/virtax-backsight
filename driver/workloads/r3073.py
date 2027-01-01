"""#3073 (P 0.1.27 / F 0.1.28, I6a'): two starts on one worker that read the same nanosecond get one vmm socket
name, and one start ends the other's vmm ("vmm is gone"). Trigger: many starts from points at the same instant on
one worker with no spare vmm ready; I6a' flags a machine that leaves running with no op or fault on it."""

ROW, CLAUSE, P, F = "3073", "I6a'", "0.1.27", "0.1.28"


def build(rng, pm):
    pm.apply("create")
    pm.apply("capture", "m0", after_s=round(rng.uniform(2, 4), 3))
    p = sorted(pm.points)[-1]
    for _ in range(rng.randint(4, 8)):
        pm.apply("start_from_point", point=p, group="burst", on="same_as:m0")
    return []
