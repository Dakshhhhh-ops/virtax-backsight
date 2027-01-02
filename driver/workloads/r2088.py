"""#2088 (P 0.1.21 / F 0.1.22, I3c; EXPLORATORY row, prereg/exploratory.yaml, never counted in Stage 1): a machine
made from a point is checked only for whether its devices line up with the point's by name and kind, never for
whether the disk given to a block is that point's own. Given a copy of an earlier point's disk, the start is answered
ok and the guest carries on from the later point's memory over the earlier disk (maintainer 2026-12-25: "Tests of our
own are accepted today with an unrelated disk as the boot, a copy of an earlier point's disk, a copy grown since, and
a copy written since"). F refuses such a start at the control node before it proposes it (0.1.22 notes: "A machine
is made from a point only over that point's own disks: a copy of the point's disk, or the very disk the point was
taken of. Any other disk is refused, naming the block."; v0.1.22 control/bin/src/machine.rs own_disks ->
cluster/src/apply.rs point_disks_refused / holds_what_it_holds; v0.1.21 has neither).

Trigger: two waited captures of one machine GAP_S apart (the probe flushes a log record every 50 ms between them),
then a start from the later point with the probe's block `backsight` copied from the earlier point's frozen disk
(driver arg probe_disk_from, driver/driver.py _start_from_point). Every other block is the later point's own.
On P the copy's after-start hook makes the probe read its disk back: the memory it carries holds m_s = the last seq
flushed before the later capture, the disk holds the log only up to the earlier one, so prefix_end < m_s (I3c; I3a
sees the same gap against the parent's flushes). No op answers anything but ok. On F the start is refused
(error:<code>), no copy runs, nothing is judged against it: the trial is valid (an op error is an outcome,
docs/method.md) and clean.

A second start, from the later point over its own disks, is the control inside the trial: it must be clean on both
arms, so a P trial that flags it is a harness fault, not the bug."""

ROW, CLAUSE, P, F = "2088", "I3c", "0.1.21", "0.1.22"
GAP_S = (8, 12)  # between the two captures: some 100-200 flushed records the earlier disk lacks


def build(rng, pm):
    pm.apply("create")
    early = pm.apply("capture", "m0", after_s=round(rng.uniform(3, 5), 3))["point"]
    late = pm.apply("capture", "m0", after_s=round(rng.uniform(*GAP_S), 3))["point"]
    pm.apply("start_from_point", point=late, probe_disk_from=early)  # the bug: P ok over the wrong disk, F refused
    pm.apply("start_from_point", point=late, after_s=round(rng.uniform(1, 2), 3))  # control: the point's own disks
    return []
