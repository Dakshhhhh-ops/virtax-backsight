"""#2027 (P 0.1.21 / F 0.1.22, I6g; EXPLORATORY row, prereg/exploratory.yaml, never counted in Stage 1): a machine
made with `most` and asked to shrink below what its guest can give back keeps that memory, and the record says the
size asked. 0.1.21 gives such a shrink up when its wait ends and the guest keeps what it holds (maintainer, on 0.1.21:
"What the cluster records as the machine's size still being what was asked follows in a later release"; v0.1.21
worker/bin/src/work/alter.rs `resize` sets only `running.altered.asked`). F records what the machine reached (0.1.22
notes: "A machine's memory in the record is what it reached when its guest kept some back."; v0.1.22 alter.rs
`tell_reached` registers `Change::Reached`, rules 11, which a new cluster is raised to at once).
Trigger from the issue's case A, without its hibernate (one node): a machine of 1 CPU and 256 MiB with `most` 2 GiB
(driver arg most_memory), grown to 2 GiB, then HELD of /dev/urandom written to /dev/shm so the guest cannot give it
up, then shrunk to 256 MiB. /dev/shm is sized at boot (half of 256 MiB), so it is remounted larger first, and the
fill is two writes so each ends well inside the driver's 30 s exec timeout. As r2869, the record is read again
READ_AFTER_S after the shrink's answer, more than B, so that I6g judges it as settled against the probe's size
records (MemTotal, every 5 s). On P the record says 256 MiB while MemTotal stays above 1.3 GiB: I6g fires. On F the
record is amended to what the machine keeps about 10 s after the ask, before the read: clean. Both resizes are
answered ok on both releases. The grow has no read_after_s, so I6g does not judge it."""

ROW, CLAUSE, P, F = "2027", "I6g", "0.1.21", "0.1.22"
MiB = 1 << 20
MEMORY = 256 * MiB
MOST = 2048 * MiB
HELD_MIB = 1300  # more than the guest can give back of 2 GiB, well inside /dev/shm once remounted
HELD = ["mount -o remount,size=1700m /dev/shm",
        f"dd if=/dev/urandom of=/dev/shm/held1 bs=1M count={HELD_MIB // 2} 2>/dev/null",
        f"dd if=/dev/urandom of=/dev/shm/held2 bs=1M count={HELD_MIB // 2} 2>/dev/null"]
READ_AFTER_S = 35  # > B: the read of the record is settled (checker/i6g_memory.py)


def build(rng, pm):
    pm.apply("create", cpus=1, memory=MEMORY, most_memory=MOST)
    pm.apply("resize", "m0", memory=MOST, after_s=round(rng.uniform(3, 5), 3))  # the growth the shrink must undo
    pm.apply("resize", "m0", memory=MEMORY, exec_before=HELD, read_after_s=READ_AFTER_S,
             after_s=round(rng.uniform(3, 5), 3))
    return []
