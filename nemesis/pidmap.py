"""pid -> [machine ids] for a fault target, taken just before the fault fires, so I6a' can tell a caused exit from
an uncaused one.

A vmm's socket is named by the wall clock (issue #3073), so a vmm pid cannot be tied to one machine from outside.
The map is therefore conservative: every pid in the target unit's cgroup maps to every machine the API places on
that worker. Over-attributing can only hide an I6a' violation, never invent one. virtax-control runs no machine.
"""

from __future__ import annotations

import os

NO_MACHINES = {"virtax-control", "virtax-ingress", "virtax-console", "virtax-unanswered"}


def cgroup_pids(cgroup_dir: str) -> list[int]:
    pids: list[int] = []
    for root, _dirs, files in os.walk(cgroup_dir):
        if "cgroup.procs" in files:
            with open(os.path.join(root, "cgroup.procs")) as f:
                pids += [int(x) for x in f.read().split()]
    return sorted(set(pids))


def unit_pids(unit: str, run) -> list[int]:
    """Every pid in a systemd unit's cgroup (cgroup v2). `run(argv) -> stdout str`."""
    cg = run(["systemctl", "show", "-p", "ControlGroup", "--value", f"{unit}.service"]).strip()
    if not cg:
        return []
    return cgroup_pids("/sys/fs/cgroup" + cg)


def machines_on(client, node: str | None) -> list[str]:
    return sorted(str(m.id) for m in client.machine.list(on=node) if m.on)


def build(target: str, pids: list[int], client=None, node: str | None = None) -> dict:
    if target in NO_MACHINES:
        machines = []
    else:  # "*" = every machine: used when the API cannot be asked (e.g. control is the one stopped)
        machines = ["*"] if client is None else machines_on(client, node)
    return {str(pid): machines for pid in pids}
