"""Runs one op schedule (driver/generator.py) against a live cluster through the blocking virtax SDK and writes
src=driver records to the recorder.

SDK calls, as the 0.1.20 wheel defines them (virtax/_sync/*.py; the wheel matrix/install.sh installs from the
release bucket) and https://docs.virtax.dev/reference/python-sdk. None of them takes a timeout; the driver keeps its
own deadline (Driver._bounded):
  client.image.oci(ref) -> FromOci (disk.from_image + ready)   client.image.point(point, disk=) -> FromPoint
  client.machine.create(start, cpus=, memory=, env=, services=, devices=, on=, name=, labels=, stop_signal=,
      wait=True) -> Arrival (Arrived | CalledOff | Overtaken); a machine from a point takes only devices, on and
      how it is described: no env, no services (they come from the point)
  client.machine.capture(m, wait=) -> Point(id, ready, failed, shape.devices, disks: (name, disk))
  client.point.ready(p) -> Point        client.disk.create(size, name=, wait=True)   client.disk.copy(d, name=, wait=True)
  client.machine.{pause,resume,hibernate,wake,start,stop}(m, wait=) -> Arrival | Wanted; stop(force=, grace=)
  client.machine.move(m, to=, wait=True) -> Arrival; client.machine.back(m) -> Placed
  client.machine.add_service(m, UsesService(service=, config=)): a running machine's guest service is handed the new
      config (Configure); client.machine.remove(m, disks="all"); client.point.remove(p); client.disk.grow(d, size)
  client.machine.plug(m, BlockDevice(...)); client.machine.unplug(m, name); client.machine.list()
  client.machine.resize(m, cpus=, memory=) -> Placed (the same at v0.1.25 and v0.1.26); its shape.memory is the record
      as the change left it, the size asked, on both (control/bin/src/machine.rs `resized` answers what it proposed);
      the worker amends the record to what the machine keeps only after its vmm answered (0.1.26, #2869), so a
      resize reads the record again later (args.read_after_s)
  client.machine.get(m).waiting / .on / .shape.devices; client.cluster.totals().memory
  client.inside.exec(m, argv, timeout=) as command: command.end(); iterate until Exited
  client.network.create(name=) -> Network(id)
Failures are virtax.VirtaxError subclasses carrying `.failure` (sdk/python/README.md "Failures").

Devices. Every machine the driver creates has a net device eth0 (the trial's network, or the row's args.net), an
unmounted raw block `backsight` of PROBE_DISK_BYTES (the probe's disk log: image/Dockerfile BACKSIGHT_DISK=backsight,
found by block serial), and the row's data disks; a create with args.probe_grow_early (#2847) gets instead a probe
disk made from the trial image and grown before it is ready (Driver._probe_grow_early). A machine from a point must be
given a device for every device of the point, by name ("A fork matches its devices to the point's by name, and refuses anything else",
docs.virtax.dev/build/fork.md): the driver copies each frozen disk of the point and gives it under its name (so the
child's `backsight` block is a copy of the parent's log as of the point), and a net device of the same name on the
same network; a start_from_point with args.probe_disk_from (#2088) copies instead the `backsight` disk of that earlier
point, so the point's memory runs over an older log.

Lineage. BACKSIGHT_LINEAGE goes in the env at create, and the same lineage in the config of the guest service
`backsight` ({"lineage": L}), which the probe's guest service writes for the probe to tag with (probe/src/guest.rs).
A machine from a point keeps the point's env and service config, so right after it arrives the driver hands its
guest service the child's own config (machine.add_service), and the probe tags canary pages and disk records with
the child's lineage from then on. Its outcome is in the record's args.lineage_config. Pages a child writes before
that carry the parent's lineage, which I2a allows.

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

from checker._history import STOP_GRACE_S

LINEAGE_ENV = "BACKSIGHT_LINEAGE"
ECHO_ENV = "BACKSIGHT_ECHO"
LINEAGE_LABEL = "backsight-lineage"
DISK_LABEL = {"backsight-disk": "driver"}  # on every disk the driver makes, so cleanup finds one that never got a symbol
GUEST_SERVICE = "backsight"      # the probe's guest service (scripts/services.toml)
PROBE_DISK = "backsight"         # block name the probe looks for (image/Dockerfile BACKSIGHT_DISK)
PROBE_DISK_BYTES = 256 << 20     # the probe's disk log: raw, unmounted
NET_NAME = "eth0"
TRIAL_NET = "nt"                 # symbolic network of a trial's machines when the row names none
# Making a trial's disks and pulling its boot image is not an op under test, so B does not bound it: on GitHub
# runners the boot image's pull took over 30 s in about 1 trial in 4 of rows #1992 and #2099 (2 January 2027)
PREP_BOUND_S = 300.0
CANCEL_WAIT_S = 10.0             # how long a cancelled call may take to end after its client is closed
MAKES_MACHINE = ("create", "start_from_point", "fork")


def needs(o: dict) -> list:
    """The symbols an op must find made: its point for start_from_point and point.remove, else its machine (create
    makes one), the disk it grows or plugs, and the machine an `on: same_as:<m>` placement names."""
    op, a = o["op"], o["args"]
    if op == "start_from_point" or (op == "remove" and o["machine"] is None):
        syms = [o["point"]]
    else:
        syms = [] if op == "create" else [o["machine"]]
    if op in ("grow", "plug"):
        syms.append(a["disk"])
    if a.get("probe_disk_from"):  # row #2088: the earlier point the probe's block is copied from
        syms.append(a["probe_disk_from"])
    if isinstance(a.get("on"), str) and a["on"].startswith("same_as:"):
        syms.append(a["on"].split(":", 1)[1])
    return [s for s in syms if s is not None]


def makes(o: dict) -> list:
    """The symbols an op makes: a capture's or fork's point, and the machine of create, start_from_point and fork."""
    op = o["op"]
    out = [o["point"]] if op in ("capture", "fork") else []
    if op in MAKES_MACHINE:
        out.append(o["args"]["child"] if op == "fork" else o["machine"])
    return [s for s in out if s is not None]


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
                 prep_bound_s: float = PREP_BOUND_S, probe_env: dict | None = None, echo_at: str | None = None,
                 sleep=time.sleep):
        self.new_client = client_factory
        self.client = client_factory()
        self.rec = recorder
        self.image = image
        self.bound_s = float(bound_s)  # B: the checker's liveness bound (prereg/prereg.yaml), kept by the driver
        self.prep_bound_s = float(prep_bound_s)
        self.workers = workers
        self.probe_env = dict(probe_env or {})
        self.echo_at = echo_at  # host:port of the echo peer as guests reach it
        self._echo_peer = None
        self.sleep = sleep
        self.ids: dict[str, str] = {}        # symbolic m/p/d/n -> real id
        self.addresses: dict[str, list] = {}  # symbolic machine -> its net addresses, kept after removal (#2979)
        self.unmade: set[str] = set()  # symbols whose making op ended without one (timeout, refusal, not sent)
        self._lock = threading.Lock()

    # --- schedule -----------------------------------------------------------------------------------------------
    def run(self, schedule: dict) -> None:
        ops = schedule["ops"]
        # A plugged disk is made before any op, as a user has it ready: made inside the schedule, it would put a disk
        # create (about 1 s) between the plug and the ops before it, and #2058 needs the plug in the same worker pass
        # as the captures asked just before it. Not an op under test, but it must not hang the trial.
        for o in ops:
            if o["op"] == "plug":
                a = o["args"]
                self._bounded(self.client, self.prep_bound_s, lambda c, a=a: self._disk(
                    c, a.get("disk_size", 1 << 30), a["disk"], f"backsight-{a['disk']}"))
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
                    self._close(c)
            i = j

    def op(self, o: dict, client, barrier=None, skip_wait: bool = False) -> dict:
        args = o["args"]
        if args.get("after_s") and not skip_wait:
            self.sleep(args["after_s"])
        missing = [s for s in needs(o) if s not in self.ids]
        if missing:
            if not all(self._is_unmade(x) for x in missing):  # never tried: the schedule is wrong, not virtax
                raise RuntimeError(f"{o['op_id']}: {o['op']} names {missing}, which no earlier op made")
            return self._not_sent(o, missing)
        for cmd in args.get("exec_before", ()):
            self._exec(client, self.ids[o["machine"]], cmd)
        extra = {}
        if o["op"] == "fork":
            extra["parent"] = self.ids.get(o["machine"])
        if args.get("until_waiting"):
            extra["until_met"] = self._until_waiting(client, self.ids[o["machine"]], args["until_waiting"],
                                                     args.get("until_timeout_s", 120))
        prep = getattr(self, "_prep_" + o["op"], None)
        if prep is not None:  # making disks and the boot disk is not the op under test, but must not hang the trial
            try:
                o = {**o, "_prep": self._bounded(client, self.prep_bound_s, lambda c: prep(c, o))}
            except TimeoutError:
                client = self._renew(client)
                raise RuntimeError(f"{o['op_id']}: preparing {o['op']} took longer than {self.prep_bound_s:g} s") from None
        if barrier is not None:
            barrier.wait()
        self.rec.notify({"signal": "op_start", "op_id": o["op_id"], "op": o["op"],
                         "machine": self.ids.get(o["machine"]), "t": self.rec.now()})
        t_req = self.rec.now()
        machine = point = None
        try:
            result, machine, point = self._bounded(client, self.op_bound(o), lambda c: getattr(self, "_" + o["op"])(c, o))
            status = status_of(result)
        except Exception as e:  # noqa: BLE001 - virtax answers are outcomes; anything else is a harness error
            if isinstance(e, TimeoutError):
                client = self._renew(client)
            status = error_status(e)
            if status is None:
                raise
        t_ack = self.rec.now()
        if o["op"] != "fork":  # a fork's machine is its child, or null when no child arrived
            machine = machine or self.ids.get(o["machine"])
        point = point or self.ids.get(o["point"])
        if o["op"] == "grow" and args["disk"].endswith("." + PROBE_DISK) and status == "ok":
            extra["disk_bytes"] = args["size"]  # the probe's `size` record reads this disk (I6b size, row #2821)
        elif o["op"] == "resize" and status == "ok":
            extra.update(self._resized(client, o, result))
        elif o["op"] == "create" and status == "ok":
            # the probe disk's size as created (_devices), so I6b's size check judges every trial, not only after a
            # grow; before 2027-01-02 only grow recorded it, and real histories without a grow had no API size
            # (report/mutation_real.py: M13 never caught on Stage 1 F histories)
            grown = o["_prep"].get("probe_grow")
            # a probe disk grown before it was made (#2847): the size its grow was answered with, or, refused, as made
            extra["disk_bytes"] = PROBE_DISK_BYTES if grown is None else (
                grown["answered"] if grown["status"] == "ok" else grown["made_size"])
        if o["op"] == "create" and o["_prep"].get("probe_grow") is not None:
            extra["probe_grow"] = o["_prep"]["probe_grow"]
        self.unmade.update(x for x in makes(o) if x not in self.ids)
        if o["op"] in MAKES_MACHINE:
            new = args["child"] if o["op"] == "fork" else o["machine"]
            addr = next(iter(self.addresses.get(new) or ()), None) if machine else None
            if addr is not None:
                extra["addr"] = str(addr)
            if o["op"] != "create" and machine is not None and status == "ok":
                extra["lineage_config"] = self._give_lineage(client, machine, args["lineage"])
        return self.rec.emit({"src": "driver", "op": o["op"], "op_id": o["op_id"],
                              "args": {**args, **extra, "sym": {"machine": o["machine"], "point": o["point"]}},
                              "t_req": t_req, "t_ack": t_ack, "status": status, "machine": machine, "point": point})

    def _resized(self, client, o: dict, placed) -> dict:
        """What the API says of a resize: `answered_memory`, the answer's shape.memory, and, with args.read_after_s,
        `read_memory` (shape.memory of machine.get that long after the answer) at `t_read`, the get's answer, or
        `read_status` when the get failed. The read is not the op: t_ack stays the resize's answer (I6g)."""
        out = {"answered_memory": placed.shape.memory}
        wait = o["args"].get("read_after_s")
        if not wait:
            return out
        self.sleep(wait)
        mid = self.ids[o["machine"]]
        try:
            got = self._bounded(client, self.bound_s, lambda c: c.machine.get(mid))
        except Exception as e:  # noqa: BLE001 - virtax answers are outcomes; anything else is a harness error
            if isinstance(e, TimeoutError):
                self._renew(client)
            status = error_status(e)
            if status is None:
                raise
            return {**out, "read_status": status}
        return {**out, "read_memory": got.shape.memory, "t_read": self.rec.now()}

    def _is_unmade(self, sym: str) -> bool:
        """sym, or the machine whose disk it is (d<m>.<name>, phase_model.probe_disk), was never made."""
        return sym in self.unmade or (sym.startswith("d") and "." in sym and sym[1:].split(".", 1)[0] in self.unmade)

    def _not_sent(self, o: dict, missing: list) -> dict:
        """An op naming a machine or point an earlier op never made (its capture timed out, say) cannot be asked. That
        is the earlier op's outcome, already recorded, so the trial goes on: the op is recorded as not sent, with no
        machine, so no clause reads it as asked of virtax, and what it would have made is unmade in turn."""
        self.unmade.update(makes(o))
        t = self.rec.now()
        return self.rec.emit({"src": "driver", "op": o["op"], "op_id": o["op_id"],
                              "args": {**o["args"], "missing": missing, "sym": {"machine": o["machine"], "point": o["point"]}},
                              "t_req": t, "t_ack": t, "status": "not_sent", "machine": None, "point": None})

    # --- helpers ------------------------------------------------------------------------------------------------
    def op_bound(self, o: dict) -> float:
        """The deadline the driver keeps for an op, as the checker judges it (checker/_history.py Index.bound): B,
        plus the stop grace for a stop that is not forced."""
        a = o["args"]
        if o["op"] == "stop" and not a.get("force"):
            return self.bound_s + float(a.get("grace_s", STOP_GRACE_S))
        return self.bound_s

    def _bounded(self, client, limit_s: float, fn):
        """fn(client), given up after limit_s seconds: the SDK takes no timeout, so the call runs on its own thread and,
        at the deadline, its client is closed, which ends the gRPC calls in flight on it, and TimeoutError is raised.
        The caller must not use that client again (_renew)."""
        box: dict = {}

        def call():
            try:
                box["r"] = fn(client)
            except BaseException as e:  # noqa: BLE001 - handed to the caller as it is
                box["e"] = e

        t = threading.Thread(target=call, name="backsight-op", daemon=True)
        t.start()
        t.join(limit_s)
        if t.is_alive():
            self._close(client)
            t.join(CANCEL_WAIT_S)
            raise TimeoutError(f"no answer within {limit_s:g} s")
        if "e" in box:
            raise box["e"]
        return box["r"]

    def _renew(self, client):
        """A client given up by _bounded is closed; the driver's own one is replaced."""
        if client is self.client:
            self.client = self.new_client()
            return self.client
        return client

    @staticmethod
    def _close(client) -> None:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - closing twice, or a transport already gone
            pass

    def _give_lineage(self, client, machine_id: str, lineage: str) -> str:
        """Hand a machine from a point its own lineage through its guest service config: ok or error:<code>."""
        vx = _virtax()
        try:
            self._bounded(client, self.bound_s, lambda c: c.machine.add_service(
                machine_id, vx.UsesService(service=GUEST_SERVICE, config={"lineage": lineage})))
            return "ok"
        except Exception as e:  # noqa: BLE001
            if isinstance(e, TimeoutError):
                self._renew(client)
            status = error_status(e)
            if status is None:
                raise
            return status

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

    def _disk(self, client, size: int, sym: str, name: str):
        disk = client.disk.create(size, name=name, labels=DISK_LABEL, wait=True)
        with self._lock:
            self.ids[sym] = disk.id
        return disk

    def _net(self, client, o):
        a = o["args"]
        address = self.addresses.get(a["address_of"], [None])[0] if a.get("address_of") else None
        return _virtax().NetDevice(network=self._network(client, a.get("net") or TRIAL_NET), name=NET_NAME,
                                   address=address, egress=a.get("egress"))

    def _devices(self, client, o):
        """eth0, the probe's unmounted `backsight` block, and the row's data disks (created here, before t_req)."""
        vx = _virtax()
        args, m = o["args"], o["machine"]
        probe_sym = f"d{m}.{PROBE_DISK}"
        if "probe_grow_early" in args:  # made and grown by _probe_grow_early just before
            probe_id = self.ids[probe_sym]
        else:
            probe_id = self._disk(client, PROBE_DISK_BYTES, probe_sym, f"backsight-{m}-{PROBE_DISK}").id
        devices = [self._net(client, o), vx.BlockDevice(disk=probe_id, name=PROBE_DISK)]
        for name, dsym in args.get("disks", {}).items():
            disk = self._disk(client, args.get("disk_size", 1 << 30), dsym, f"backsight-{dsym}")
            devices.append(vx.BlockDevice(disk=disk.id, name=name, mount_at=args.get("mount_at")))
        return devices

    def _from_point(self, client, p, sym: str, lineage: str, on=None, frozen_from=None):
        """A machine from point p (ready): a copy of each of its frozen disks under the same name, the boot copy as
        the start, and a net device for each of its net devices, on the same network (docs.virtax.dev/build/fork.md).
        frozen_from (row #2088): {block name: frozen disk id} copied in place of p's own disk of that name."""
        vx = _virtax()
        frozen = {d.name: d.disk for d in p.disks} | (frozen_from or {})
        copies, devices = {}, []
        for name, disk in sorted(frozen.items()):
            copies[name] = client.disk.copy(disk, name=f"backsight-{sym}-{name}", labels=DISK_LABEL, wait=True)
            with self._lock:
                self.ids[f"d{sym}.{name}"] = copies[name].id  # removed with the machine; by cleanup if it never came
        for d in p.shape.devices:
            if hasattr(d, "network"):
                devices.append(vx.NetDevice(network=d.network, name=d.name, egress=getattr(d, "egress", None)))
            elif d.name != "boot":
                devices.append(vx.BlockDevice(disk=copies[d.name].id, name=d.name, mount_at=getattr(d, "mount_at", None)))
        start = client.image.point(p.id, disk=copies["boot"].id)
        kw = {"on": on} if on is not None else {}
        return client.machine.create(start, devices=devices, name=f"backsight-{sym}",
                                     labels={LINEAGE_LABEL: lineage}, wait=True, **kw)

    def _arrived_id(self, sym, result):
        if type(result).__name__ in ("Arrived", "CalledOff", "Overtaken"):
            self._remember(sym, result.machine)
            return result.machine.id
        return None

    # --- ops ------------------------------------------------------------------------------------------------------
    def _prep_create(self, client, o):
        # the early grow goes first, so its disk is still being made from the image when the grow is asked (#2847)
        grown = self._probe_grow_early(client, o) if "probe_grow_early" in o["args"] else None
        return {"start": client.image.oci(self.image, name=f"backsight-{o['machine']}-boot", labels=DISK_LABEL),
                "devices": self._devices(client, o), "probe_grow": grown}

    def _probe_grow_early(self, client, o) -> dict:
        """Row #2847: the probe's disk made from the trial image, not waited for, grown at once to args.probe_grow_early,
        then waited for. What virtax answered: `status` (ok | error:<code>) and `answered` (the grow answer's size), the
        from_image and grow answers' `ready` (False: the grow was asked of a disk still being made), and `made_size`, the
        size of the disk once ready, which is what a machine given it has."""
        m = o["machine"]
        sym = f"d{m}.{PROBE_DISK}"
        disk = client.disk.from_image(self.image, name=f"backsight-{m}-{PROBE_DISK}", labels=DISK_LABEL)
        with self._lock:
            self.ids[sym] = disk.id  # removed with the machine; by cleanup if it never came
        out = {"asked_ready": disk.ready, "answered": None, "answer_ready": None}
        try:
            g = client.disk.grow(disk.id, o["args"]["probe_grow_early"])
            out.update(status="ok", answered=g.size, answer_ready=g.ready)
        except Exception as e:  # noqa: BLE001 - virtax answers are outcomes; anything else is a harness error
            status = error_status(e)
            if status is None:
                raise
            out["status"] = status
        out["made_size"] = client.disk.ready(disk.id).size
        return out

    def _create(self, client, o):
        vx = _virtax()
        a = o["args"]
        env = {LINEAGE_ENV: a["lineage"], **self.probe_env}
        if a.get("echo"):
            env[ECHO_ENV] = self._echo()
        kw = {k: a[k] for k in ("cpus", "stop_signal") if k in a}
        if "most_memory" in a:  # row #2027: room to grow its memory while it runs; no other create gives `most`
            kw["most"] = vx.MostGiven(memory=a["most_memory"])
        if "memory" in a:
            kw["memory"] = self._memory(client, a["memory"])
        if "on" in a:
            kw["on"] = self._on(client, a["on"])
        r = client.machine.create(o["_prep"]["start"], env=env, devices=o["_prep"]["devices"],
                                  services=[vx.UsesService(service=GUEST_SERVICE, config={"lineage": a["lineage"]})],
                                  name=f"backsight-{o['machine']}", labels={LINEAGE_LABEL: a["lineage"]},
                                  wait=True, **kw)
        return r, self._arrived_id(o["machine"], r), None

    def _start_from_point(self, client, o):
        a = o["args"]
        p = client.point.ready(self.ids[o["point"]])
        if p.failed:
            return p, None, p.id
        frozen_from = None
        if "probe_disk_from" in a:  # row #2088: the probe's block from an earlier point of the same machine
            q = client.point.ready(self.ids[a["probe_disk_from"]])
            frozen_from = {PROBE_DISK: next(d.disk for d in q.disks if d.name == PROBE_DISK)}
        r = self._from_point(client, p, o["machine"], a["lineage"], self._on(client, a["on"]) if "on" in a else None,
                             frozen_from)
        return r, self._arrived_id(o["machine"], r), p.id

    def _capture(self, client, o):
        p = client.machine.capture(self.ids[o["machine"]], wait=o["args"].get("wait", True))
        self.ids[o["point"]] = p.id
        return p, None, p.id

    def _fork(self, client, o):
        a = o["args"]
        p = client.machine.capture(self.ids[o["machine"]], wait=True)
        self.ids[o["point"]] = p.id
        if p.failed:
            return p, None, p.id
        r = self._from_point(client, p, a["child"], a["lineage"])
        return r, self._arrived_id(a["child"], r), p.id

    def _move(self, client, o):
        mid = self.ids[o["machine"]]
        self.rec.follow_moving(client, mid)
        return client.machine.move(mid, to=o["args"].get("to"), wait=True), None, None

    def _back(self, client, o):
        return client.machine.back(self.ids[o["machine"]]), None, None

    def _phase_op(self, client, o, **kw):
        fn = getattr(client.machine, o["op"])
        mid = self.ids[o["machine"]]
        return fn(mid, **kw, wait=o["args"].get("wait", True) is not False), None, None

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
        return client.machine.plug(self.ids[o["machine"]], vx.BlockDevice(disk=self.ids[o["args"]["disk"]],
                                                                          name=o["args"]["name"])), None, None

    def _unplug(self, client, o):
        return client.machine.unplug(self.ids[o["machine"]], o["args"]["name"]), None, None

    def _resize(self, client, o):
        kw = {k: o["args"][k] for k in ("cpus", "memory") if k in o["args"]}
        return client.machine.resize(self.ids[o["machine"]], **kw), None, None

    # --- end of trial ---------------------------------------------------------------------------------------------
    def cleanup(self) -> None:
        """Force-stop and remove every machine, point and disk of this trial, as recorded driver ops (c<n>), so the
        next trial starts on a fresh machine set and I6c can compare pool use with the baseline."""
        n = 0
        known = set(self.ids.values())
        try:  # machines whose create was given up at the deadline, and so never got a symbol, are this trial's too
            for placed in self._bounded(self.client, self.bound_s, lambda c: c.machine.list()):
                if LINEAGE_LABEL in (getattr(placed, "labels", None) or {}) and placed.id not in known:
                    self.ids[f"mleak{n}"] = placed.id
                    n += 1
        except TimeoutError:
            self._renew(self.client)
        # points whose capture was given up at the deadline: made later ("a point keeps its machine's labels",
        # docs.virtax.dev concepts/points), their frozen disks would stay in the pool into the next trial (I6c)
        try:
            for pt in self._bounded(self.client, self.bound_s, lambda c: c.point.list()):
                if LINEAGE_LABEL in (getattr(pt, "labels", None) or {}) and pt.id not in known:
                    self.ids[f"pleak{n}"] = pt.id
                    n += 1
        except TimeoutError:
            self._renew(self.client)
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
        gone = set()
        for sym in sorted(s for s in self.ids if s[0] == "d"):
            try:
                self.client.disk.remove(self.ids[sym])
            except Exception as e:  # noqa: BLE001 - already removed with its machine (disks="all")
                if error_status(e) is None:
                    raise
            gone.add(self.ids[sym])
        # a disk whose making was given up at the deadline (a boot disk still pulling its image) has no symbol; left
        # behind, it becomes ready during the next trial and moves that trial's pool use off its baseline (I6c)
        try:
            left = self._bounded(self.client, self.bound_s, lambda c: c.disk.list(labels=DISK_LABEL))
        except TimeoutError:
            self._renew(self.client)
            left = []
        for d in left:
            if d.id in gone:
                continue
            try:
                self.client.disk.remove(d.id)
            except Exception as e:  # noqa: BLE001 - removed meanwhile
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
