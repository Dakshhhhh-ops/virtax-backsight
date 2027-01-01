"""#2447 (P 0.1.24 / F 0.1.25, I1c): CLOCK_MONOTONIC moves on by the whole pause but stands still through a
hibernation. Trigger from the issue's table: pauses of 5 s and 25 s, a hibernation of 10 s, on one probe machine;
the probe samples the clocks every pi, so I1c compares the advance across each suspension."""

ROW, CLAUSE, P, F = "2447", "I1c", "0.1.24", "0.1.25"


def build(rng, pm):
    pm.apply("create")
    for _ in range(2):
        hold = round(rng.uniform(5, 25), 3)
        pm.apply("pause", "m0", after_s=round(rng.uniform(1, 3), 3))
        pm.apply("resume", "m0", after_s=hold)
        pm.apply("hibernate", "m0", after_s=round(rng.uniform(1, 3), 3))
        pm.apply("wake", "m0", after_s=round(rng.uniform(5, 15), 3))
    return []
