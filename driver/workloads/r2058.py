"""#2058 (P 0.1.20 / F 0.1.21, I6a): two captures right after each other, then a disk plugged in at once; the second
point becomes ready and no machine ever starts from it ("the state has 6 devices where the machine has 5").
Trigger from `gh issue view 2058 -R boxd-sh/virtax`: capture, capture, plug, start from P2. Plugged 5 s later it
works (8 of 8), so the plug delay stays near 0. The machine from P1 is the issue's own control."""

ROW, CLAUSE, P, F = "2058", "I6a", "0.1.20", "0.1.21"


def build(rng, pm):
    pm.apply("create", data_disks=0)
    m = "m0"
    pm.apply("capture", m, after_s=round(rng.uniform(1, 3), 3))
    pm.apply("capture", m)
    pm.apply("plug", m, after_s=round(rng.choice((0, 0, 0.1, 0.3)), 3))
    p1, p2 = sorted(pm.points)[-2:]
    pm.apply("start_from_point", point=p2)
    pm.apply("start_from_point", point=p1)
    return []
