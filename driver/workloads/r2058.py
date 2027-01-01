"""#2058 (P 0.1.20 / F 0.1.21, I6a): two captures asked one right after the other, then a disk plugged in at once; the
second point becomes ready and no machine ever starts from it ("the state has 6 devices where the machine has 5").
Trigger from `gh issue view 2058 -R boxd-sh/virtax` (dead-point.sh): `vx machine capture M` twice, which does not wait
for the point to be ready, then `vx machine plug M block extra D` with D made beforehand, then wait for P2 and start
from it. The worker makes a machine's device changes before the captures that still wait (`Job::Reconcile` in
worker/bin/src/work.rs at v0.1.20), so P2 is saved with the new disk while its record names the devices from before.
Both captures are therefore asked without waiting, and the plug's disk is made before the trial's first op (driver.py
run), as the script makes D first. Plugged 5 s later it works (8 of 8), so the plug delay stays near 0. The machine
from P1 is the issue's own control; one capture in the same worker pass as the plug is enough (maintainer's comment),
so P1 can be hit too. On P the start from P2 never reaches running: the driver gives up at B and I6a fires. On F a
capture asked before a change of devices is taken before it, so both starts run."""

ROW, CLAUSE, P, F = "2058", "I6a", "0.1.20", "0.1.21"
MiB = 1 << 20


def build(rng, pm):
    pm.apply("create", data_disks=0)
    m = "m0"
    pm.apply("capture", m, wait=False, after_s=round(rng.uniform(1, 3), 3))
    pm.apply("capture", m, wait=False)
    pm.apply("plug", m, name="extra", disk_size=64 * MiB, after_s=round(rng.choice((0, 0, 0.1, 0.3)), 3))
    p1, p2 = sorted(pm.points)[-2:]
    pm.apply("start_from_point", point=p2)
    pm.apply("start_from_point", point=p1)
    return []
