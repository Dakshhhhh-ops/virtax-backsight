"""#2821 (P 0.1.25 / F 0.1.26, I6b size): a disk grown while the link between its vmm and the storage server is down
keeps its old size in the running machine. On rejoin the vmm reads the new capacity but does not tell the guest; F does.
Trigger: virtax-storage is ended (SIGKILL; the unit's Restart=on-failure brings it back after RestartSec, 2 s) right
before the grow of a running machine's disk is asked, so the grow lands while the link is down. A `restart` fault would
not do: `systemctl restart` returns only once the new server is up, before the grow is sent.
The disk grown is the probe's own (`backsight`), since the probe's `size` record is BLKGETSIZE64 of that disk only; the
grow's record carries args.disk_bytes (driver.py), which I6b compares with the guest's size at settled instants. It is a
whole disk, not one still made from an image, which keeps #2847 out of the signature."""

from driver.driver import PROBE_DISK_BYTES

ROW, CLAUSE, P, F = "2821", "I6b", "0.1.25", "0.1.26"
MiB = 1 << 20


def build(rng, pm):
    m = pm.apply("create")["machine"]
    grow = pm.apply("grow", disk=pm.probe_disk(m), size=PROBE_DISK_BYTES + rng.choice((64, 128, 256)) * MiB,
                    after_s=round(rng.uniform(2, 4), 3))
    return [{"fault": "kill", "target": "virtax-storage",
             "trigger": {"on": "op_start", "op_id": grow["op_id"], "delay_s": 0}}]
