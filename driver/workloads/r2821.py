"""#2821 (P 0.1.25 / F 0.1.26, I6b size): a disk grown while the link between its vmm and the storage server is down
keeps its old size in the running machine. Trigger: restart virtax-storage (unit from installer/node/systemd in
boxd-sh/virtax) and grow the disk of a running machine while it is down. Only whole disks are grown (not ones still
made from an image) to keep #2847 out of the signature."""

ROW, CLAUSE, P, F = "2821", "I6b", "0.1.25", "0.1.26"
GiB = 1 << 30


def build(rng, pm):
    pm.apply("create", data_disks=1, disk_size=1 * GiB)
    grow = pm.apply("grow", disk="d0", size=rng.choice((2, 3, 4)) * GiB, after_s=round(rng.uniform(2, 4), 3))
    return [{"fault": "restart", "target": "virtax-storage",
             "trigger": {"on": "op_start", "op_id": grow["op_id"], "delay_s": 0}}]
