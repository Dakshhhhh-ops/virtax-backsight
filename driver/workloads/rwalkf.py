"""Blind random walk with faults (EXPLORATORY, prereg/exploratory.yaml row "walkf", never counted in Stage 1; plan and
prediction in docs/walkf.md, committed before any trial). Not a bug row: no issue, no P or F, no clause of its own.
The walk is rwalk's (driver/generator.py `random_walk`: N_OPS legal ops, at most 4 machines, no resize), drawn from
this row's own seed stream; then 2 to 4 faults on virtax-storage from the same rng, each fired just before a drawn
walk op (o1 to o39). The kinds are the two single-node faults earlier rows ran: a SIGKILL (r2821; the unit's
Restart=on-failure brings it back after 2 s) and a `systemctl restart` (r2726, r1992). A kill is never drawn right
after a kill: `systemctl kill --kill-whom=main` fails while the unit waits out its RestartSec with no main process.
Faults on the vmm or the worker are left out: they end every machine's guest, not a lifecycle the walk goes on with.

The faults fire only in an arm that runs the row's fault plan, so the row runs as arm CAL (generator.nemesis_plan:
A0 has no faults). As in r2726, virtax-storage is restarted just before the cleanup's first op, so cleanup runs on a
fresh storage server whatever the walk's faults left and the next trial does not start on a dirty pool."""

from driver.workloads.r2726 import CLEANUP_FIRST_OP

ROW, CLAUSE, P, F = "walkf", None, None, None
N_OPS = 40
TARGET = "virtax-storage"
KINDS = ("kill", "restart")
MIN_FAULTS, MAX_FAULTS = 2, 4


def build(rng, pm):
    from driver.generator import random_walk  # here, not at the top: driver.generator imports driver.workloads
    random_walk(rng, pm, N_OPS)
    plan, last = [], None
    for k in sorted(rng.sample(range(1, N_OPS), rng.randint(MIN_FAULTS, MAX_FAULTS))):
        last = "restart" if last == "kill" else rng.choice(KINDS)
        plan.append({"fault": last, "target": TARGET, "trigger": {"on": "op_start", "op_id": f"o{k}", "delay_s": 0}})
    return plan + [{"fault": "restart", "target": TARGET,
                    "trigger": {"on": "op_start", "op_id": CLEANUP_FIRST_OP, "delay_s": 0}}]
