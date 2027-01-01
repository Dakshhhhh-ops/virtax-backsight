"""#2726 (P 0.1.24 / F 0.1.26, I6a): a forced stop never ends while a write waits for room in the pool.
Trigger from the issue: a 12 GiB data disk on a 14 GiB pool, dd of /dev/urandom with oflag=direct until the machine
says "waits for room in the pool", then stop --force (0 of 6 ended within 60 s on 0.1.24).
The pool is filled by the guest's own writes on a small pool (INSTALL_ENV), not by filling the host's disk: the
issue says the worker's own disk must keep more than its 20 GiB reserve free, or the stop does end."""

ROW, CLAUSE, P, F = "2726", "I6a", "0.1.24", "0.1.26"
INSTALL_ENV = {"POOL_SIZE": "14GiB"}
GiB = 1 << 30
DD = "sh -c 'nohup dd if=/dev/urandom of=/dev/vdb bs=1M oflag=direct >/dev/null 2>&1 &'"


def build(rng, pm):
    pm.apply("create", data_disks=1, disk_size=12 * GiB, cpus=2, memory=512 << 20)
    pm.apply("stop", "m0", force=True, exec_before=[DD], until_waiting="room in the pool", until_timeout_s=600)
    return []
