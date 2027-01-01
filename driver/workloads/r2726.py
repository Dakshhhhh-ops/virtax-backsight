"""#2726 (P 0.1.24 / F 0.1.26, I6a): a forced stop never ends while a write waits for room in the pool.
Trigger from the issue: a 12 GiB data disk on a 14 GiB pool, dd of /dev/urandom with oflag=direct until the machine
says "waits for room in the pool" (worker/bin/src/link.rs at v0.1.24), then stop --force (0 of 6 ended within 60 s on
0.1.24; 0.4 to 1.3 s on F). The pool is filled by the guest's own writes on a small pool (INSTALL_ENV), not by filling
the host's disk: the issue says the worker's own disk must keep more than its 20 GiB reserve free, or the stop does end.
dd writes the data disk found by its serial (data0), never the probe's disk log.

"Restarting the storage server ends such a stop" (maintainer, in the issue). On P the trial's own cleanup stop would
hang too and leave the pool full for the next seed, so virtax-storage is restarted just before the cleanup's first op
(c0, the forced stop of m0), on both arms: after the row's stop has been judged, so it cannot hide the hang."""

ROW, CLAUSE, P, F = "2726", "I6a", "0.1.24", "0.1.26"
INSTALL_ENV = {"POOL_SIZE": "14GiB"}
GiB = 1 << 30
DD = ("d=$(grep -lx data0 /sys/block/*/serial | cut -d/ -f4); "
      "setsid nohup dd if=/dev/urandom of=/dev/$d bs=1M oflag=direct >/dev/null 2>&1 </dev/null &")
CLEANUP_FIRST_OP = "c0"  # driver.py cleanup: the forced stop of m0


def build(rng, pm):
    pm.apply("create", data_disks=1, disk_size=12 * GiB, cpus=2, memory=512 << 20)
    pm.apply("stop", "m0", force=True, exec_before=[DD], until_waiting="room in the pool", until_timeout_s=900)
    return [{"fault": "restart", "target": "virtax-storage",
             "trigger": {"on": "op_start", "op_id": CLEANUP_FIRST_OP, "delay_s": 0}}]
