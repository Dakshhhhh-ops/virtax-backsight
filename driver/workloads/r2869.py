"""#2869 (P 0.1.25 / F 0.1.26, I6g; EXPLORATORY row, prereg/exploratory.yaml, never counted in Stage 1): a machine
made without `most` that is asked to shrink is recorded at the size asked, while its guest keeps all its memory. F
records such a shrink at what the machine keeps (0.1.26 notes: "A shrink a machine did not wholly make is recorded at
what the machine keeps, each time it is asked, with or without `most`").
Trigger from the issue (one node, Alpine, 1 CPU, 1,280 MiB, no `most`): 500 MiB written to /dev/shm so the guest
cannot give it up, then machine.resize(memory=256 MiB); the record said 256 MiB from +2 s to +87 s while the guest's
MemTotal stayed 1,213 MiB. The driver never gives `most` (driver/driver.py _create), so every machine it makes is the
issue's "no-most" one. One shrink only: a second shrink to the same size is #2849, another bug.

The resize's answer is the record before the worker amends it (the size asked on both releases), so the driver reads
the record again READ_AFTER_S after the answer, more than B (30 s, prereg/prereg.yaml) so that I6g judges it as
settled; the probe's size records (MemTotal, every 5 s) after that read are compared with it, through the rest of the
trial's wall time, its settle and its observe hold."""

ROW, CLAUSE, P, F = "2869", "I6g", "0.1.25", "0.1.26"
MiB = 1 << 20
MEMORY = 1280 * MiB
SHRINK_TO = 256 * MiB
HELD = "dd if=/dev/urandom of=/dev/shm/held bs=1M count=500 2>/dev/null"  # the issue's 500 MiB the guest keeps
READ_AFTER_S = 35  # > B: the read of the record is settled (checker/i6g_memory.py)


def build(rng, pm):
    pm.apply("create", cpus=1, memory=MEMORY)
    pm.apply("resize", "m0", memory=SHRINK_TO, exec_before=[HELD], read_after_s=READ_AFTER_S,
             after_s=round(rng.uniform(3, 5), 3))
    return []
