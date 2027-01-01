"""Faults on virtax's own processes, fired on this host with sudo (single-node mode) or over ssh (rig mode).

Units are the ones virtax installs (installer/node/systemd in https://github.com/boxd-sh/virtax): virtax-control,
virtax-storage, virtax-worker, virtax-ingress, virtax-console, virtax-unanswered. vmm processes run inside the
worker's cgroup, so "kill virtax-vmm" is a SIGKILL of the vmm pids found there.

A fault spec: {"fault": kill|restart|stop|cont|reset|netem|pool_fill, "target": unit | dev | path | domain,
"args": {...}, "duration_s": optional (auto-heal), "trigger": {...} (nemesis/triggers.py)}.
Each fired fault is written as a src=nemesis record: fault, target, t_send, pid_map, trigger.
"""

from __future__ import annotations

import shlex
import subprocess
import threading

from nemesis import pidmap

UNITS = ("virtax-control", "virtax-storage", "virtax-worker", "virtax-ingress", "virtax-console",
         "virtax-unanswered")
FAULTS = ("kill", "restart", "stop", "cont", "reset", "netem", "pool_fill")
FILL_FILE = "backsight-fill"


class Faults:
    def __init__(self, recorder, *, client=None, node: str | None = None, sudo: bool = True,
                 ssh: str | None = None, run=None):
        self.rec = recorder
        self.client = client
        self.node = node
        self.prefix = (["ssh", ssh] if ssh else []) + (["sudo", "-n"] if sudo else [])
        self._run = run or self._subprocess
        self._heal: list = []
        self._lock = threading.Lock()

    def _subprocess(self, argv: list[str]) -> str:
        return subprocess.run(argv, check=True, capture_output=True, text=True, timeout=120).stdout

    def sh(self, argv: list[str]) -> str:
        if self.prefix[:1] == ["ssh"]:  # ssh joins argv into one remote shell line
            return self._run(self.prefix + [" ".join(shlex.quote(a) for a in argv)])
        return self._run(self.prefix + argv)

    def _main_pid(self, unit: str) -> int:
        return int(self.sh(["systemctl", "show", "-p", "MainPID", "--value", f"{unit}.service"]).strip() or 0)

    def _pid_map(self, target: str, pids: list[int]) -> dict:
        client = None if target == "virtax-control" else self.client
        return pidmap.build(target, pids, client, self.node)

    def fire(self, spec: dict, trigger: dict | None = None) -> dict:
        fault, target, args = spec["fault"], spec["target"], spec.get("args", {})
        if fault not in FAULTS:
            raise ValueError(f"unknown fault {fault}")
        pids: list[int] = []
        if fault in ("kill", "restart", "stop", "cont"):
            if target == "virtax-vmm":
                pids = pidmap.unit_pids("virtax-worker", self.sh)
                pids = [p for p in pids if p != self._main_pid("virtax-worker")]
            elif target in UNITS:
                pids = [self._main_pid(target)]
            else:
                raise ValueError(f"unknown unit {target}")
        pid_map = self._pid_map("virtax-worker" if target == "virtax-vmm" else target, pids)
        t_send = self.rec.now()
        rec = self.rec.emit({"src": "nemesis", "fault": fault, "target": target, "t_send": t_send,
                             "pid_map": pid_map, "trigger": trigger or spec.get("trigger")})
        self._apply(fault, target, args, pids)
        if spec.get("duration_s"):
            threading.Timer(spec["duration_s"], self.heal).start()
        return rec

    def _apply(self, fault: str, target: str, args: dict, pids: list[int]) -> None:
        if fault == "kill":
            if target == "virtax-vmm":
                if pids:
                    self.sh(["kill", "-KILL", *map(str, pids)])
            else:
                self.sh(["systemctl", "kill", "--kill-whom=main", "-s", "SIGKILL", f"{target}.service"])
        elif fault == "restart":
            self.sh(["systemctl", "restart", f"{target}.service"])
        elif fault == "stop":
            self.sh(["kill", "-STOP", *map(str, pids)])
            self._on_heal(lambda: self.sh(["kill", "-CONT", *map(str, pids)]))
        elif fault == "cont":
            self.sh(["kill", "-CONT", *map(str, pids)])
        elif fault == "reset":  # rig only: power-cut a worker VM
            self.sh(["virsh", "reset", target])
        elif fault == "netem":
            netem = []
            if args.get("delay_ms"):
                netem += ["delay", f"{args['delay_ms']}ms"]
            if args.get("loss_pct"):
                netem += ["loss", f"{args['loss_pct']}%"]
            self.sh(["tc", "qdisc", "replace", "dev", target, "root", "netem", *(netem or ["loss", "100%"])])
            self._on_heal(lambda: self.sh(["tc", "qdisc", "del", "dev", target, "root"]))
        elif fault == "pool_fill":
            # target = the directory holding a file pool; leave args.leave_bytes free on its file system
            leave = int(args.get("leave_bytes", 0))
            free = int(self.sh(["df", "--output=avail", "-B1", target]).split()[-1])
            path = f"{target.rstrip('/')}/{FILL_FILE}"
            if free > leave:
                self.sh(["fallocate", "-l", str(free - leave), path])
            self._on_heal(lambda: self.sh(["rm", "-f", path]))

    def _on_heal(self, fn) -> None:
        with self._lock:
            self._heal.append(fn)

    def heal(self) -> None:
        """Undo every fault that leaves state behind (SIGCONT, netem off, fill file gone). Safe to call twice."""
        with self._lock:
            todo, self._heal = self._heal, []
        for fn in reversed(todo):
            try:
                fn()
            except subprocess.CalledProcessError:
                pass  # already healed (process gone, qdisc removed)
