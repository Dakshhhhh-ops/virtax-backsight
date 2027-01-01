"""#1987 (P 0.1.19 / F 0.1.20, I3c): a capture refused at 64 memory layers is tried again and becomes ready with
memory newer than its disk. Trigger (the issue's repro.sh, path 1): keep 63 points, ask for one more, wait 20 s while
it is refused, remove the 63 so the retry goes through, start from that point, stop it with --force, start it again so
it has only its disk.
The probe's disk log and memory header give I3c."""

ROW, CLAUSE, P, F = "1987", "I3c", "0.1.19", "0.1.20"
HELD = 63
REFUSED_S = 20  # how long the 64th capture sits refused; fewer writes are lost the shorter it is (296 vs 59 rows)


def build(rng, pm):
    pm.apply("create", data_disks=1, mount_at="/data")
    for i in range(HELD):
        pm.apply("capture", "m0", after_s=round(rng.uniform(1, 3), 3) if i == 0 else 0)
    held = sorted(pm.points, key=lambda p: int(p[1:]))
    pm.apply("capture", "m0", wait=False)  # the 64th: refused, then tried again
    last = sorted(pm.points, key=lambda p: int(p[1:]))[-1]
    for i, p in enumerate(held):  # repro.sh sleeps 20 s while the 64th is refused, so a pass freezes its disk early
        pm.apply("remove", point=p, **({"after_s": REFUSED_S} if i == 0 else {}))
    rec = pm.apply("start_from_point", point=last)
    child = rec["machine"]
    pm.apply("stop", child, force=True, after_s=round(rng.uniform(1, 3), 3))
    pm.apply("start", child)
    return []
