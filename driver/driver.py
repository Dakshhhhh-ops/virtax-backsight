"""Runs one op schedule (driver/generator.py) against a live cluster through the blocking virtax SDK and writes
src=driver records to the recorder.

SDK calls, as defined in https://github.com/boxd-sh/virtax/tree/main/sdk/python/src/virtax/_async (virtax.Client
has the same names, blocking) and https://docs.virtax.dev/reference/python-sdk:
  client.image.oci(ref) -> FromOci            client.image.point(point, timeout=) -> FromPoint (waits point ready)
  client.machine.create(start, cpus=, memory=, env=, devices=, on=, labels=, stop_signal=, wait=True, timeout=)
      -> Arrival (Arrived | CalledOff | Overtaken); a machine from a point takes no env, only devices/on/labels
  client.machine.capture(m, wait=, timeout=) -> Point(id, ready, failed)
  client.machine.{pause,resume,hibernate,wake,start,stop}(m, wait=True, timeout=) -> Arrival; stop(force=, grace=)
  client.machine.move(m, to=, wait=True, timeout=) -> Arrival; client.machine.back(m) -> Placed
  client.machine.remove(m, disks="all"); client.point.remove(p); client.disk.create(size, name=, wait=True)
  client.disk.grow(disk, size); client.machine.plug(m, BlockDevice(...)); client.machine.unplug(m, name)
  client.machine.get(m).waiting / .on / .shape.devices; client.cluster.totals().memory
  client.inside.exec(m, argv) as command: command.end(); iterate until Exited
  client.network.create(name=) -> Network(id)
Failures are virtax.VirtaxError subclasses carrying `.failure` (sdk/python/README.md "Failures").

Lineage: BACKSIGHT_LINEAGE goes in the env at create. A machine from a point cannot take env, so its guest keeps
the parent's env; its own lineage is carried in the driver record's args.lineage and the label backsight-lineage,
and the checker maps machine -> lineage through those records.

Record shape (docs/history-schema.md): `machine` is the machine the op acts on; for create, start_from_point and fork
it is the NEW machine (null if none arrived), with args.lineage its lineage and, for fork, args.parent the machine
that was captured. Ops that make a machine also carry args.addr, the first net address virtax gave it.

Echo (I6b, row #2979): a create with args.echo gets BACKSIGHT_ECHO=<echo_at>, the echo peer (driver/echo_peer.py) the
probe's echo client talks to. Without an explicit echo_at the driver starts its own peer on this host at the first such
create, reached at this host's default-route address, and stops it in close(). A machine from a point keeps its
parent's env, so its echo client too.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

LINEAGE_ENV = "BACKSIGHT_LINEAGE"
ECHO_ENV = "BACKSIGHT_ECHO"
LINEAGE_LABEL = "backsight-lineage"
MAKES_MACHINE = ("create", "start_from_point", "fork")


def _virtax():
    import virtax  # imported late: this module must load on machines without the SDK (tests, Windows)

    return virtax


def status_of(result) -> str:
    """ok | error:<code> for an SDK Arrival, a Point, or anything else returned without raising."""
    name = type(result).__name__
    if name == "CalledOff":
        return f"error:called_off:{result.doing}"
    if name == "Overtaken":
        return "error:overtaken"
    if name == "Point" and getattr(result, "failed", None):
        return "error:point_failed"
    return "ok"


def error_status(e: BaseException) -> str | None:
    """error:<code> for failures that are virtax's answer (an op outcome); None for harness errors."""
    if isinstance(e, TimeoutError):
        return "error:timeout"
    try:
        vx = _virtax()
    except ImportError:
        return None
    if isinstance(e, vx.VirtaxError):
        failure = getattr(e, "failure", None)
        return f"error:{type(e).__name__}" + (f".{type(failure).__name__}" if failure is not None else "")
    return None


class Driver:
    def __init__(self, client_factory, recorder, *, image: str, bound_s: float = 120.0, workers: int = 1,
                 probe_env: dict | None = None, echo_at: str | None = None, sleep=time.sleep):
        self.new_client = client_factory
        self.client = client_factory()
        self.rec = recorder
        self.image = image
        self.bound = timedelta(seconds=bound_s)
        self.workers = workers
        self.probe_env = dict(probe_env or {})
        self.echo_at = echo_at  # host:port of the echo peer as guests reach it
        self._echo_peer = None
        self.sleep = sleep
        self.ids: dict[str, str] = {}        # symbolic m/p/d/n -> real id
        self.addresses: dict[str, list] = {}  # symbolic machine -> its net addresses, kept after removal (#2979)
        self._lock = threading.Lock()

    # --- schedule -----------------------------------------------------------------------------------------------
    def run(self, schedule: dict) -> None:
        ops = schedule["ops"]
        i = 0
        while i < len(ops):
            group = ops[i]["args"].get("group")
            j = i + 1
            while group is not None and j < len(ops) and ops[j]["args"].get("group") == group:
                j += 1
            if j - i == 1:
                self.op(ops[i], self.client)
            else:  # ops of one group are sent at the same instant, one client each
                batch = ops[i:j]
                clients = [self.new_client() for _ in batch]
                for o in batch:  # waits before the burst happen once, not per thread
                    if o["args"].get("after_s"):
                        self.sleep(o["args"]["after_s"])
                barrier = threading.Barrier(len(batch))
                with ThreadPoolExecutor(len(batch)) as pool:
                    list(pool.map(lambda oc: self.op(oc[0], oc[1], barrier=barrier, skip_wait=True),
                                  zip(batch, clients)))
                for c in clients:
                    c.close()
            i = j

    def op(self, o: dict, client, barrier=None, skip_wait: bool = False) -> dict:
        args = o["args"]
        if args.get("after_s") and not skip_wait:
            self.sleep(args["after_s"])
        for cmd in args.get("exec_before", ()):
            self._exec(client, self.ids[o["machine"]], cmd)
        extra = {}
        if o["op"] == "fork":
            extra["parent"] = self.ids.get(o["machine"])
        if args.get("until_waiting"):
            extra["until_met"] = self._until_waiting(client, self.ids[o["machine"]], args["until_waiting"],
                                                     args.get("until_timeout_s", 120))
        if barrier is not None:
            barrier.wait()
        self.rec.notify({"signal": "op_start", "op_id": o["op_id"], "op": o["op"],
                         "machine": self.ids.get(o["machine"]), "t": self.rec.now()})
        t_req = self.rec.now()
        machine = point = None
        try:
            result, machine, point = getattr(self, "_" + o["op"])(client, o)
            status = status_of(result)
        except Exception as e:  # noqa: BLE001 - virtax answers are outcomes; anything else is a harness error
            status = error_status(e)
            if status is None:
                raise
        t_ack = self.rec.now()
        if o["op"] != "fork":  # a fork's machine is its child, or null when no child arrived
            machine = machine or self.ids.get(o["machine"])
        point = point or self.ids.get(o["point"])
        if o["op"] in MAKES_MACHINE:
            new = args["child"] if o["op"] == "fork" else o["machine"]
            addr = next(iter(self.addresses.get(new) or ()), None) if machine else None
            if addr is not None:
                extra["addr"] = str(addr)
        return self.rec.emit({"src": "driver", "op": o["op"], "op_id": o["op_id"],
                              "args": {**args, **extra, "sym": {"machine": o["machine"], "point": o["point"]}},
                              "t_req": t_req, "t_ack": t_ack, "status": status, "machine": machine, "point": point})

    # --- helpers ------------------------------------------------------------------------------------------------
    def _wait(self, **kw):
        return {"wait": True, "timeout": self.bound, **kw}

    def _exec(self, client, machine_id: str, cmd: str) -> None:
        with client.inside.exec(machine_id, ["sh", "-c", cmd], timeout=timedelta(seconds=30)) as command:
            command.end()
            for _ in command:
                pass

    def _until_waiting(self, client, machine_id: str, words: str, limit_s: float) -> bool:
        end = time.monotonic() + limit_s
        while time.monotonic() < end:
            if words in (client.machine.get(machine_id).waiting or ""):
                return True
            self.sleep(1)
        return False

    def _echo(self) -> str:
        with self._lock:
            if self.echo_at is None:
                from driver.echo_peer import EchoPeer, reachable_ip

                self._echo_peer = EchoPeer().start()
                self.echo_at = f"{reachable_ip()}:{self._echo_peer.port}"
            return self.echo_at

    def _memory(self, client, value):
        if isinstance(value, str) and value.startswith("worker_fraction:"):
            per_worker = client.cluster.totals().memory // max(1, self.workers)
            return int(per_worker * float(value.split(":", 1)[1])) // (1 << 20) << 20
        return value

    def _on(self, client, value):
        if isinstance(value, str) and value.startswith("same_as:"):
            return client.machine.get(self.ids[value.split(":", 1)[1]]).on
        return value

    def _network(self, client, sym: str) -> str:
        with self._lock:
            if sym not in self.ids:
                self.ids[sym] = client.network.create(name=f"backsight-{sym}").id
            return self.ids[sym]

    def _remember(self, sym: str, placed) -> None:
        with self._lock:
            self.ids[sym] = placed.id
            self.addresses[sym] = [d.address for d in placed.shape.devices if getattr(d, "address", None)]

    def _devices(self, client, o):
        vx = _virtax()
        args, devices = o["args"], []
        for name, dsym in args.get("disks", {}).items():
            disk = client.disk.create(args.get("disk_size", 1 << 30), name=f"backsight-{dsym}", wait=True)
            self.ids[dsym] = disk.id
            devices.append(vx.BlockDevice(disk=disk.id, name=name, mount_at=args.get("mount_at")))
        if args.get("net"):
            address = self.addresses.get(args["address_of"], [None])[0] if args.get("address_of") else None
            devices.append(vx.NetDevice(network=self._network(client, args["net"]), address=address,
                                        egress=args.get("egress")))
        return devices

    def _arrived_id(self, sym, result):
        if type(result).__name__ in ("Arrived", "CalledOff", "Overtaken"):
            self._remember(sym, result.machine)
            return result.machine.id
        return None

    # --- ops ------------------------------------------------------------------------------------------------------
    def _create(self, client, o):
        a = o["args"]
        env = {LINEAGE_ENV: a["lineage"], **self.probe_env}
        if a.get("echo"):
            env[ECHO_ENV] = self._echo()
        kw = {k: a[k] for k in ("cpus", "stop_signal") if k in a}
        if "memory" in a:
            kw["memory"] = self._memory(client, a["memory"])
        if "on" in a:
            kw["on"] = self._on(client, a["on"])
        start = client.image.oci(self.image, timeout=self.bound)
        r = client.machine.create(start, env=env, devices=self._devices(client, o), name=f"backsight-{o['machine']}",
                                  labels={LINEAGE_LABEL: a["lineage"]}, **kw, **self._wait())
        return r, self._arrived_id(o["machine"], r), None

    def _start_from_point(self, client, o):
        a = o["args"]
        start = client.image.point(self.ids[o["point"]], timeout=self.bound)
        kw = {"on": self._on(client, a["on"])} if "on" in a else {}
        r = client.machine.create(start, name=f"backsight-{o['machine']}", labels={LINEAGE_LABEL: a["lineage"]},
                                  **kw, **self._wait())
        return r, self._arrived_id(o["machine"], r), self.ids[o["point"]]

    def _capture(self, client, o):
        wait = o["args"].get("wait", True)
        p = client.machine.capture(self.ids[o["machine"]], wait=wait, timeout=self.bound if wait else None)
        self.ids[o["point"]] = p.id
        return p, None, p.id

    def _fork(self, client, o):
        a = o["args"]
        p = client.machine.capture(self.ids[o["machine"]], wait=True, timeout=self.bound)
        self.ids[o["point"]] = p.id
        if p.failed:
            return p, None, p.id
        start = client.image.point(p.id, timeout=self.bound)
        r = client.machine.create(start, name=f"backsight-{a['child']}", labels={LINEAGE_LABEL: a["lineage"]},
                                  **self._wait())
        return r, self._arrived_id(a["child"], r), p.id

    def _move(self, client, o):
        mid = self.ids[o["machine"]]
        self.rec.follow_moving(client, mid)
        return client.machine.move(mid, to=o["args"].get("to"), **self._wait()), None, None

    def _back(self, client, o):
        return client.machine.back(self.ids[o["machine"]]), None, None

    def _phase_op(self, client, o, **kw):
        fn = getattr(client.machine, o["op"])
        mid = self.ids[o["machine"]]
        if o["args"].get("wait", True):
            return fn(mid, **kw, **self._wait()), None, None
        return fn(mid, **kw), None, None

    def _pause(self, client, o):
        return self._phase_op(client, o)

    def _resume(self, client, o):
        return self._phase_op(client, o)

    def _hibernate(self, client, o):
        return self._phase_op(client, o)

    def _wake(self, client, o):
        return self._phase_op(client, o)

    def _start(self, client, o):
        return self._phase_op(client, o)

    def _stop(self, client, o):
        a = o["args"]
        kw = {"force": a["force"]} if "force" in a else {}
        if "grace_s" in a:
            kw["grace"] = timedelta(seconds=a["grace_s"])
        return self._phase_op(client, o, **kw)

    def _remove(self, client, o):
        # removed things leave self.ids so cleanup() does not remove them twice; addresses stay for #2979
        if o["machine"] is None:
            pid = self.ids[o["point"]]
            r = client.point.remove(pid)
            self.ids.pop(o["point"])
            return r, None, pid
        mid = self.ids[o["machine"]]
        r = client.machine.remove(mid, disks="all")
        self.ids.pop(o["machine"])
        return r, mid, None

    def _grow(self, client, o):
        return client.disk.grow(self.ids[o["args"]["disk"]], o["args"]["size"]), None, None

    def _plug(self, client, o):
        vx = _virtax()
        a = o["args"]
        disk = client.disk.create(a.get("disk_size", 1 << 30), name=f"backsight-{a['disk']}", wait=True)
        self.ids[a["disk"]] = disk.id
        return client.machine.plug(self.ids[o["machine"]], vx.BlockDevice(disk=disk.id, name=a["name"])), None, None

    def _unplug(self, client, o):
        return client.machine.unplug(self.ids[o["machine"]], o["args"]["name"]), None, None

    # --- end of trial ---------------------------------------------------------------------------------------------
    def cleanup(self) -> None:
        """Force-stop and remove every machine, point and disk of this trial, as recorded driver ops (c<n>), so the
        next trial starts on a fresh machine set and I6c can compare pool use with the baseline."""
        n = 0
        for sym, real in sorted(self.ids.items()):
            if sym[0] != "m":
                continue
            for op, args in (("stop", {"force": True}), ("remove", {})):
                self.op({"op_id": f"c{n}", "op": op, "machine": sym, "point": None, "args": args}, self.client)
                n += 1
        for sym in sorted(s for s in self.ids if s[0] == "p"):
            self.op({"op_id": f"c{n}", "op": "remove", "machine": None, "point": sym, "args": {}}, self.client)
            n += 1
        for sym in sorted(s for s in self.ids if s[0] == "d"):
            try:
                self.client.disk.remove(self.ids[sym])
            except Exception as e:  # noqa: BLE001 - already removed with its machine (disks="all")
                if error_status(e) is None:
                    raise
        for sym in sorted(s for s in self.ids if s[0] == "n"):
            try:
                self.client.network.remove(self.ids[sym])
            except Exception as e:  # noqa: BLE001
                if error_status(e) is None:
                    raise

    def close(self) -> None:
        self.client.close()
        if self._echo_peer is not None:
            self._echo_peer.close()
