"""#2051 (P 0.1.20 / F 0.1.22, I6a): a disk that a program holds a file open on is unplugged, the machine is
hibernated at once, and the wake never ends ("the state has 6 devices where the machine has 5").
From the issue's table: hibernated at once 12 of 12 on 0.1.20; 90 s later 0 of 5; so hibernate follows at ~0 s."""

ROW, CLAUSE, P, F = "2051", "I6a", "0.1.20", "0.1.22"
HOLD_OPEN = "sh -c 'nohup sh -c \"exec 3>>/data/held; sleep 1000000\" >/dev/null 2>&1 &'"


def build(rng, pm):
    for _ in range(rng.choice((1, 2))):
        rec = pm.apply("create", data_disks=1, mount_at="/data")
        m = rec["machine"]
        pm.apply("unplug", m, after_s=round(rng.uniform(1, 3), 3), exec_before=[HOLD_OPEN])
        pm.apply("hibernate", m, after_s=round(rng.choice((0, 0, 0.2)), 3))
        pm.apply("wake", m, after_s=round(rng.uniform(0.5, 2), 3))
    return []
