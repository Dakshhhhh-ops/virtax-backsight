"""#1992 (EXPLORATORY row, prereg/exploratory.yaml, never counted in Stage 1; P 0.1.19 / F 0.1.20, I6a): a machine
whose write waits for room in the pool can no longer be stopped, not even with --force ("no more in three minutes",
and once ten and a half). The 0.1.20 notes: "A machine with a write waiting for room can be stopped by force."
Trigger from the issue, the same as #2726's (driver/workloads/r2726.py, which is #1992 coming back on 0.1.24): a 12
GiB data disk on a 14 GiB pool, dd of /dev/urandom with oflag=direct until the machine says its disk "waits for room in
the pool" (worker/bin/src/link.rs at v0.1.19 and v0.1.20, the same words), then stop --force. dd writes the data disk
found by its serial (data0), never the probe's disk log.

"systemctl restart virtax-storage" ended the stop in the issue, so virtax-storage is restarted just before the
cleanup's first op on both arms, after the row's stop has been judged, so the next seed does not start on a full pool."""

from driver.workloads.r2726 import CLEANUP_FIRST_OP, DD, GiB, INSTALL_ENV  # noqa: F401 - the same setup as #2726

ROW, CLAUSE, P, F = "1992", "I6a", "0.1.19", "0.1.20"


def build(rng, pm):
    pm.apply("create", data_disks=1, disk_size=12 * GiB, cpus=2, memory=512 << 20)
    pm.apply("stop", "m0", force=True, exec_before=[DD], until_waiting="room in the pool", until_timeout_s=900)
    return [{"fault": "restart", "target": "virtax-storage",
             "trigger": {"on": "op_start", "op_id": CLEANUP_FIRST_OP, "delay_s": 0}}]
