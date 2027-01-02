"""#2980 (P 0.1.26 / F 0.1.27, I5): the first getrandom after two machines carry on from one point can be the same
in both (2 of 48 copies in the report). Trigger: one point, two or three starts from it at once. The hook's sample
(src=probe kind=entropy) comes after the guest's reseed and cannot show it; the first of each copy's own drawer samples
(kind=entropy_draw) can (docs/method.md, I5)."""

ROW, CLAUSE, P, F = "2980", "I5", "0.1.26", "0.1.27"


def build(rng, pm):
    pm.apply("create")
    pm.apply("capture", "m0", after_s=round(rng.uniform(2, 4), 3))
    p = sorted(pm.points)[-1]
    for _ in range(rng.choice((2, 3))):
        pm.apply("start_from_point", point=p, group="g0")
    return []
