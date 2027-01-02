"""#3052 (P 0.1.26 / F 0.1.27, I6d; EXPLORATORY row, prereg/exploratory.yaml, never counted in Stage 1): a capture
asked while the machine's disk waits for room in the pool holds the machine still for 30 s at each try, again and
again, while its phase stays running. F waits for room with the machine running (0.1.27 notes).
Trigger from the issue (one node, a pool of 8 GiB in a file): a guest writes its own data disk until the machine says
its disk "waits for room in the pool", then a capture is asked of it; the point is removed later (the issue removed it
after 95 s, and the machine stood still until the try under way ended). The issue fills the pool from a first machine
and captures a second one that then also writes; one machine whose own writes fill the pool is the same condition
(the captured machine's disk waits for room), with one op fewer.
The pool is filled by the guest's writes on a small pool (INSTALL_ENV), as #2726 does, not by nemesis pool_fill:
pool_fill fills the host file system under the pool file, which is not the pool's own accounting of room ("keeps
2 GiB for new disks, points and memory") that makes a disk wait. dd writes the data disk found by its serial (data0),
never the probe's disk log.

The capture is not waited for: on P its point never becomes ready while the disk waits, so a waited capture would
end in the driver's timeout at B with no point to remove. Not waited for, I1d and I6d excuse it as a hold from its
request for at most B (checker._history.Index.held_windows: capture until its point is ready, at most B); on P the
machine is still frozen for the REMOVE_AFTER_S - B seconds after that and until the try under way ends, about 30 s
more, all of it running, unheld and silent, which I6d flags past tau_frozen (5 s)."""

ROW, CLAUSE, P, F = "3052", "I6d", "0.1.26", "0.1.27"
INSTALL_ENV = {"POOL_SIZE": "8GiB"}
GiB = 1 << 30
DATA_DISK = 7 * GiB  # more than the pool has room for once its 2 GiB reserve, the boot and probe disks are kept
DD = ("d=$(grep -lx data0 /sys/block/*/serial | cut -d/ -f4); "
      "setsid nohup dd if=/dev/urandom of=/dev/$d bs=1M oflag=direct >/dev/null 2>&1 </dev/null &")
WAITING = "room in the pool"  # the machine's `waiting` line once a write waits (the issue's text, 0.1.26)
REMOVE_AFTER_S = 60  # the capture stays wanted this long: 30 s past its B-long hold excuse on P


def build(rng, pm):
    pm.apply("create", data_disks=1, disk_size=DATA_DISK, cpus=2, memory=512 << 20)
    pm.apply("capture", "m0", wait=False, exec_before=[DD], until_waiting=WAITING, until_timeout_s=900,
             after_s=round(rng.uniform(1, 3), 3))
    pm.apply("remove", point="p0", after_s=REMOVE_AFTER_S)
    return []
