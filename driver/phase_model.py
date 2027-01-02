"""Phase model of legal virtax lifecycle ops, used by the generator and by every targeted workload.

The rules come from the Python SDK docstrings (sdk/python/src/virtax/_async/machine.py, point.py, disk.py at
https://github.com/boxd-sh/virtax/tree/main/sdk/python) and https://docs.virtax.dev/reference/python-sdk:
  - capture: "a machine that is running, paused or hibernated"
  - move: "a running or a paused machine"; back: a machine the cluster moved (needs 2 workers)
  - pause: running; resume: paused
  - hibernate: "a running or a paused machine"; wake: "a hibernated machine"
  - stop: running, paused or hibernated; start: stopped
  - remove: "a stopped or a hibernated machine"
  - plug/unplug: not while hibernated ("A hibernated machine can't be plugged or unplugged", issue #2051)
  - grow: a disk that exists, to a larger size
  - resize: "Gives a running machine this many processors and this much memory from now on, more or fewer than
    before, and never more than the limit it was given (OverMost)" (machine.py at v0.1.25 and v0.1.26 alike); past
    its limit is virtax's answer (OverMost, NoRoom), an outcome, so only the phase is modelled. Rows ask it
    (driver/workloads/r2869.py); the random walk never does (WALK_EXCLUDED)
Machines, points and disks are symbolic here (m0, p0, d0); driver.py maps them to real ids.
"""

from __future__ import annotations

import copy

from driver.driver import PROBE_DISK, PROBE_DISK_BYTES

# Contract ops (docs/history-schema.md) plus plug/unplug, which rows #2058 and #2051 need.
OPS = ("create", "capture", "start_from_point", "fork", "move", "back", "hibernate", "wake", "stop", "start",
       "remove", "pause", "resume", "grow", "plug", "unplug", "resize")

LEGAL_FROM = {
    "capture": {"running", "paused", "hibernated"},
    "fork": {"running", "paused"},
    "move": {"running", "paused"},
    "back": {"running", "paused"},
    "pause": {"running"},
    "resume": {"paused"},
    "hibernate": {"running", "paused"},
    "wake": {"hibernated"},
    "stop": {"running", "paused", "hibernated", "stopping"},
    "start": {"stopped"},
    "remove": {"stopped", "hibernated"},
    "plug": {"running", "paused", "stopped"},
    "unplug": {"running", "paused", "stopped"},
    "resize": {"running"},
}
# Legal ops the random walk never picks: added after Stage 1, so generic schedules and their hashes stay as they were.
WALK_EXCLUDED = ("resize",)
AFTER = {"pause": "paused", "resume": "running", "hibernate": "hibernated", "wake": "running", "stop": "stopped",
         "start": "running", "remove": "removed"}


class Illegal(ValueError):
    pass


class PhaseModel:
    """Tracks symbolic state and appends only legal ops to `ops`."""

    def __init__(self, workers: int = 1):
        self.workers = workers
        self.machines: dict[str, dict] = {}  # m -> {phase, lineage, disks: {name: d}, moved: bool}
        self.points: dict[str, dict] = {}    # p -> {of, lineage}
        self.disks: dict[str, int] = {}      # d -> size bytes (data disks: made by the row, grown by the random walk)
        self.probe_disks: dict[str, int] = {}  # the probe's disk of every machine (driver.py _devices) -> size bytes
        self.lineage_parent: dict[str, str] = {}
        self.ops: list[dict] = []
        self._n = {"m": 0, "p": 0, "d": 0, "L": 0}

    def _new(self, kind: str) -> str:
        name = f"{kind}{self._n[kind]}"
        self._n[kind] += 1
        return name

    def phase(self, m: str) -> str:
        return self.machines[m]["phase"]

    def legal(self, op: str, machine: str | None = None) -> bool:
        if op == "create":
            return True
        if op == "start_from_point":
            return bool(self.points)
        if op == "grow":
            return bool(self.disks)
        if machine is None or machine not in self.machines:
            return False
        ph = self.phase(machine)
        if ph not in LEGAL_FROM.get(op, ()):
            return False
        if op in ("move", "back") and self.workers < 2:
            return False
        if op == "back" and not self.machines[machine]["moved"]:
            return False
        if op == "unplug" and not self.machines[machine]["disks"]:
            return False
        return True

    def legal_ops(self) -> list[tuple[str, str | None]]:
        """Every (op, machine) that is legal now, in a stable order."""
        out: list[tuple[str, str | None]] = [("create", None)]
        if self.points:
            out.append(("start_from_point", None))
        if self.disks:
            out.append(("grow", None))
        for m in sorted(self.machines):
            for op in LEGAL_FROM:
                if op not in WALK_EXCLUDED and self.legal(op, m):
                    out.append((op, m))
        return out

    def _emit(self, op: str, machine: str | None, point: str | None, args: dict) -> dict:
        rec = {"op_id": f"o{len(self.ops)}", "op": op, "machine": machine, "point": point, "args": args}
        self.ops.append(rec)
        return rec

    @staticmethod
    def probe_disk(m: str) -> str:
        """The driver's symbol for machine m's probe disk (driver.py _devices and _from_point)."""
        return f"d{m}.{PROBE_DISK}"

    def _machine(self, parent_lineage: str | None, probe_bytes: int = PROBE_DISK_BYTES) -> tuple[str, str]:
        m, lin = self._new("m"), self._new("L")
        self.probe_disks[self.probe_disk(m)] = probe_bytes  # from a point: a copy of the point's
        if parent_lineage is not None:
            self.lineage_parent[lin] = parent_lineage
        self.machines[m] = {"phase": "running", "lineage": lin, "disks": {}, "moved": False}
        return m, lin

    def apply(self, op: str, machine: str | None = None, **args) -> dict:
        """Append op if legal; raise Illegal otherwise. Returns the op record (symbolic ids filled in)."""
        if op not in OPS:
            raise Illegal(f"unknown op {op}")
        if op == "create":
            m, lin = self._machine(None)
            for _ in range(args.pop("data_disks", 0)):
                d = self._new("d")
                self.disks[d] = args.get("disk_size", 1 << 30)
                self.machines[m]["disks"][f"data{len(self.machines[m]['disks'])}"] = d
            return self._emit(op, m, None, {**args, "lineage": lin, "disks": dict(self.machines[m]["disks"])})
        if op == "start_from_point":
            p = args.pop("point", None) or sorted(self.points)[-1]
            if p not in self.points:
                raise Illegal(f"no point {p}")
            m, lin = self._machine(self.points[p]["lineage"], self.points[p]["probe_bytes"])
            return self._emit(op, m, p, {**args, "lineage": lin})
        if op == "grow":
            d = args.pop("disk", None) or sorted(self.disks)[0]
            sizes = self.disks if d in self.disks else self.probe_disks
            if d not in sizes:
                raise Illegal(f"no disk {d}")
            size = args.pop("size", sizes[d] * 2)
            if size <= sizes[d]:
                raise Illegal("grow must enlarge the disk")
            sizes[d] = size
            owner = next((mm for mm, s in self.machines.items()
                          if d in s["disks"].values() or d == self.probe_disk(mm)), None)
            return self._emit(op, owner, None, {**args, "disk": d, "size": size})
        if op == "remove" and machine is None and "point" in args:  # point.remove
            p = args.pop("point")
            if p not in self.points:
                raise Illegal(f"no point {p}")
            del self.points[p]
            return self._emit(op, None, p, args)
        if not self.legal(op, machine):
            state = self.machines.get(machine, {}).get("phase", "absent")
            raise Illegal(f"{op} is not legal on {machine} ({state}, workers={self.workers})")
        if op == "resize" and not ({"cpus", "memory"} & set(args)):
            raise Illegal("resize asks for cpus, memory or both")
        st = self.machines[machine]
        probe = self.probe_disks[self.probe_disk(machine)]
        if op == "capture":
            p = self._new("p")
            self.points[p] = {"of": machine, "lineage": st["lineage"], "probe_bytes": probe}
            return self._emit(op, machine, p, args)
        if op == "fork":  # capture + start from that point, one op in the history
            p = self._new("p")
            self.points[p] = {"of": machine, "lineage": st["lineage"], "probe_bytes": probe}
            child, lin = self._machine(st["lineage"], self.points[p]["probe_bytes"])
            return self._emit(op, machine, p, {**args, "child": child, "lineage": lin})
        if op == "move":
            st["moved"] = True
        elif op == "back":
            st["moved"] = False
        elif op == "plug":
            d = self._new("d")
            self.disks[d] = args.get("disk_size", 1 << 30)
            name = args.pop("name", f"data{len(st['disks'])}")
            st["disks"][name] = d
            args = {**args, "name": name, "disk": d}
        elif op == "unplug":
            name = args.pop("name", sorted(st["disks"])[0])
            if name not in st["disks"]:
                raise Illegal(f"{machine} has no device {name}")
            args = {**args, "name": name, "disk": st["disks"].pop(name)}
        if op in AFTER:
            # a stop not waited for leaves the machine wanted stopped and maybe still running: only stop is legal
            st["phase"] = "stopping" if op == "stop" and args.get("wait") is False else AFTER[op]
            if op in ("stop", "start", "hibernate", "wake", "remove"):
                st["moved"] = False
        if op == "remove":
            del self.machines[machine]
            del self.probe_disks[self.probe_disk(machine)]  # removed with it (disks="all")
        return self._emit(op, machine, None, args)

    def snapshot(self) -> dict:
        return copy.deepcopy({"machines": self.machines, "points": self.points, "disks": self.disks,
                              "probe_disks": self.probe_disks})
