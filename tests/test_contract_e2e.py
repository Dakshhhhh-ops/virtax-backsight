"""One trial's history built through the real producer code paths, then checked (docs/history-schema.md).

Driver records come from driver.Driver running a driver.phase_model schedule against an SDK-shaped fake client;
harness records from the Recorder and matrix.runner.sample_pool; events from store.recorder.event_record on
SDK-shaped event dataclasses; probe records are JSON lines byte-identical to probe/src/report.rs encode() (the
Rust test wire_form_is_the_contract_fixture pins the same bytes), tagged as hostsvc tag() does. Everything is merged
by store.recorder.merge, written and read back with store.history, lineage-fixed, and given to checker.check.
"""
import dataclasses
import datetime
import json
import os
import sys
import types

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import checker  # noqa: E402
from driver.driver import Driver  # noqa: E402
from driver.phase_model import PhaseModel  # noqa: E402
from matrix.runner import pool_used, sample_pool  # noqa: E402
from store import history  # noqa: E402
from store.recorder import Recorder, event_record, merge  # noqa: E402

NS = 1_000_000_000
T0 = datetime.datetime(2027, 1, 1, tzinfo=datetime.timezone.utc)
PARAMS = ("epsilon_rt", "epsilon_t", "pi", "k_inflight", "B", "epsilon_ev", "delta_pool", "M")


# --- SDK-shaped events (sdk/python/src/virtax/_types/cluster.py) ---------------------------------------------------
@dataclasses.dataclass(frozen=True)
class MachineCreated:
    wire = "machine_created"
    at: int
    time: datetime.datetime
    machine: str


@dataclasses.dataclass(frozen=True)
class MachineRemoved:
    wire = "machine_removed"
    at: int
    time: datetime.datetime
    machine: str


@dataclasses.dataclass(frozen=True)
class MachinePhase:
    wire = "machine_phase"
    at: int
    time: datetime.datetime
    machine: str
    from_: str
    to: str


@dataclasses.dataclass(frozen=True)
class PointCaptured:
    wire = "point_captured"
    at: int
    time: datetime.datetime
    point: str
    of: str


@dataclasses.dataclass(frozen=True)
class PointRemoved:
    wire = "point_removed"
    at: int
    time: datetime.datetime
    point: str
    of: str


# --- SDK-shaped answers: the driver reads their type names (status_of, _arrived_id) -------------------------------
class Arrived:
    def __init__(self, machine):
        self.machine = machine


class Point:
    def __init__(self, pid):
        self.id, self.ready, self.failed = pid, True, False


class FakeCluster:
    """A virtax cluster on a fake clock: every call takes 10 ms and its events reach the recorder as it returns."""

    def __init__(self, clock):
        self.T = clock
        self.events = []  # (receive time, src=event record)
        self.n = {"m": 0, "p": 0, "at": 0}
        self.phase, self.point_of = {}, {}
        self.pool = 1000
        self.image = types.SimpleNamespace(oci=lambda ref, timeout=None: ("oci", ref),
                                           point=lambda p, timeout=None: ("point", p))
        self.network = types.SimpleNamespace(create=lambda name=None: types.SimpleNamespace(id="net_0"),
                                             remove=lambda n: None)
        self.cluster = types.SimpleNamespace(totals=lambda: types.SimpleNamespace(pool_used=self.pool))
        self.point = types.SimpleNamespace(remove=self._point_remove)
        self.machine = types.SimpleNamespace(create=self._create, capture=self._capture, stop=self._stop,
                                             start=self._start, remove=self._remove)

    def _tick(self):
        self.T[0] += 0.01

    def _ev(self, cls, **kw):
        self.n["at"] += 1
        self.events.append((self.T[0], event_record(cls(at=self.n["at"], time=T0, **kw))))

    def _phase(self, m, to):
        self._ev(MachinePhase, machine=m, from_=self.phase.get(m, "stopped"), to=to)
        self.phase[m] = to

    def _create(self, start, name=None, labels=None, env=None, devices=(), wait=True, timeout=None, **kw):
        self._tick()
        m = f"mch_{self.n['m']}"
        self.n["m"] += 1
        self._ev(MachineCreated, machine=m)
        self._phase(m, "running")
        dev = types.SimpleNamespace(address=f"10.64.0.{self.n['m'] + 1}")
        return Arrived(types.SimpleNamespace(id=m, shape=types.SimpleNamespace(devices=[dev])))

    def _capture(self, m, wait=True, timeout=None):
        self._tick()
        p = f"pnt_{self.n['p']}"
        self.n["p"] += 1
        self.point_of[p] = m
        self._ev(PointCaptured, point=p, of=m)
        return Point(p)

    def _stop(self, m, force=None, wait=True, timeout=None):
        self._tick()
        self._phase(m, "stopped")
        return Arrived(types.SimpleNamespace(id=m))

    def _start(self, m, wait=True, timeout=None):
        self._tick()
        self._phase(m, "running")
        return Arrived(types.SimpleNamespace(id=m))

    def _remove(self, m, disks=None):
        self._tick()
        self._ev(MachineRemoved, machine=m)

    def _point_remove(self, p):
        self._tick()
        self._ev(PointRemoved, point=p, of=self.point_of[p])

    def close(self):
        pass


# --- the probe's wire form (probe/src/report.rs encode) and the host service's tag (hostsvc/src/main.rs tag) ---
def probe_line(boot, seq, lineage, kind, resent=False, **fields):
    m = {"src": "probe", "boot": boot, "lineage": lineage, "seq": seq, "kind": kind, **fields}
    if resent:
        m["resent"] = True
    return json.dumps(m, sort_keys=True, separators=(",", ":")) + "\n"  # serde_json's Map is sorted


def host_tag(line, machine, worker, host_rt, rid):
    m = json.loads(line)
    for k in ("machine", "worker", "rt", "host_rt", "id"):
        m.pop(k, None)
    m.pop("worker_claim", None)  # honoured only with trust_worker_claim, which this cluster does not set
    m.update(machine=machine, worker=worker, host_rt=host_rt, id=rid)
    return json.dumps(m)


def test_probe_line_matches_the_rust_fixture():
    got = probe_line("b1", 7, "L1", "disk_read", resent=True, prefix_end=3, valid=True, fresh_nonzero=[], m_s=0)
    assert got == ('{"boot":"b1","fresh_nonzero":[],"kind":"disk_read","lineage":"L1","m_s":0,"prefix_end":3,'
                   '"resent":true,"seq":7,"src":"probe","valid":true}\n')


class Guest:
    """The probe of one boot of one machine: one seq sequence, lines as the host service forwards them."""

    def __init__(self, out, machine, lineage, boot, worker="w0", seq=0):
        self.out, self.machine, self.lineage, self.boot, self.worker, self.seq = out, machine, lineage, boot, worker, seq

    def send(self, rt, kind, resent_seq=None, worker=None, **fields):
        if resent_seq is None:
            self.seq += 1
        seq = self.seq if resent_seq is None else resent_seq
        line = probe_line(self.boot, seq, self.lineage, kind, resent=resent_seq is not None, **fields)
        tagged = host_tag(line, self.machine, worker or self.worker, rt - 0.0005, f"probe:{worker or self.worker}:{seq}")
        self.out.append((rt, json.loads(tagged)))

    def clock(self, rt, mono, rtt=None):
        extra = {"rtt": rtt} if rtt else {}
        self.send(rt, "clock", mono=mono, mono_raw=mono + 7, real=int(rt * NS) - 1_000_000, tsc=mono * 3, **extra)


class VirtaxError(Exception):
    pass


FAKE_SDK = types.SimpleNamespace(VirtaxError=VirtaxError, NetDevice=lambda **kw: types.SimpleNamespace(**kw),
                                 BlockDevice=lambda **kw: types.SimpleNamespace(**kw))


def build_trial(tmp_path, lost_flushed_write):
    T = [100.0]
    fake = FakeCluster(T)
    rec = Recorder(clock=lambda: T[0])
    drv = Driver(lambda: fake, rec, image="backsight-probe", bound_s=30.0, sleep=lambda s: T.__setitem__(0, T[0] + s))

    pm = PhaseModel(1)
    pm.apply("create", net="n0")
    pm.apply("fork", "m0", after_s=2.0)
    pm.apply("stop", "m0", force=True, after_s=2.0)
    pm.apply("start", "m0", after_s=1.0)
    head = {"src": "harness", "row": "e2e", "arm": "P", "release": "0.1.27", "seed": 1, "schedule_hash": "h"}
    baseline = pool_used(fake)
    rec.emit({**head, "kind": "trial_start", "pool_used": baseline})
    drv.run({"ops": pm.ops})
    T[0] += 0.5
    settled = rec.emit({**head, "kind": "settled"})
    T[0] += 3.0
    drv.cleanup()
    sample_pool(rec, fake, head, baseline, 30.0, 64 << 20, sleep=lambda s: T.__setitem__(0, T[0] + s),
                clock=lambda: T[0])
    rec.emit({**head, "kind": "trial_end", "harness_error": None})

    ops = {r["op_id"]: r for r in rec.records if r["src"] == "driver"}
    create, fork, stop, start = ops["o0"], ops["o1"], ops["o2"], ops["o3"]
    parent, child = create["machine"], fork["machine"]
    # gap 8: a fork's record names the new machine, its lineage, and the captured parent
    assert child != parent and fork["args"]["parent"] == parent and fork["args"]["lineage"] == "L1"
    assert create["args"]["addr"] and fork["args"]["addr"] and fork["args"]["addr"] != create["args"]["addr"]

    probe = []
    p1 = Guest(probe, parent, "L0", "b1")
    t = create["t_ack"] + 0.1
    p1.send(t, "heartbeat")
    p1.clock(t + 0.01, mono=NS)
    for s in (1, 2, 3):
        p1.send(t + 0.1 * s, "disk_flushed", s=s)
    p1.send(t + 0.5, "heartbeat")

    # the child inherits the parent's memory: its env lineage, boot id and seq counter
    c = Guest(probe, child, "L0", "b1", seq=p1.seq)
    t = fork["t_ack"] + 0.1
    c.send(t, "heartbeat")
    c.send(t + 0.01, "disk_read", prefix_end=3, valid=True, fresh_nonzero=[], m_s=3)
    c.send(t + 0.02, "heartbeat")
    # gap 4: the same line again after a reconnect through another host service; the recorder keeps the first
    c.send(t + 0.3, "heartbeat", resent_seq=c.seq, worker="w1")

    # the restarted parent is a new boot: seq and mono start again (gap 5's cousin: no clause may mix boots)
    p2 = Guest(probe, parent, "L0", "b2")
    t = start["t_ack"] + 0.1
    p2.send(t, "heartbeat")
    p2.clock(t + 0.01, mono=NS // 2)
    p2.send(t + 0.02, "disk_read", prefix_end=2 if lost_flushed_write else 3, valid=True, fresh_nonzero=[], m_s=0)

    t = settled["rt"] + 0.5
    p2.clock(t, mono=NS // 2 + 4 * NS, rtt=2_000_000)
    p2.send(t + 0.01, "heartbeat")
    c.clock(t + 0.02, mono=3 * NS, rtt=1_500_000)
    c.send(t + 0.03, "heartbeat")
    c.send(t + 0.04, "size", mem_bytes=1 << 30, disk_bytes=0)

    inproc = {"driver": [], "harness": []}
    for r in rec.records:
        inproc[r["src"]].append((r["rt"], {k: v for k, v in r.items() if k not in ("rt", "id")}))
    merged = merge({**inproc, "event": fake.events, "probe": probe})

    path = history.history_path(str(tmp_path), "e2e", "P", "0.1.27", 1)
    history.write_history(path, merged)
    history.write_env(path, {"lineage_parent": pm.lineage_parent, "pool_baseline": baseline})
    with open(os.path.join(ROOT, "prereg", "prereg.yaml"), encoding="utf-8") as f:
        params = {k: v for k, v in yaml.safe_load(f).items() if k in PARAMS}
    h = history.fix_lineage(history.read_history(path))
    return h, history.read_env(path), params, (parent, child)


@pytest.mark.parametrize("lost", [False, True])
def test_real_producers_through_checker(tmp_path, monkeypatch, lost):
    monkeypatch.setitem(sys.modules, "virtax", FAKE_SDK)  # the driver imports the SDK late, for device types
    h, env, params, (parent, child) = build_trial(tmp_path, lost)
    probe = [r for r in h if r["src"] == "probe"]
    # gap 3: rt is the recorder's, the host service's stamp is kept as host_rt
    assert all(r["rt"] != r["host_rt"] for r in probe)
    # gap 4: the resent duplicate is gone
    assert not any(r.get("resent") for r in probe)
    # gap 8 + fix_lineage: the child's probe reported its parent's env lineage; the driver's record wins
    assert {r["lineage"] for r in probe if r["machine"] == child} == {"L1"}
    assert {r["lineage"] for r in probe if r["machine"] == parent} == {"L0"}
    # gap 7: every state the recorder produced is in the checker's vocabulary
    assert {r["state"] for r in h if r["src"] == "event"} - {None} == {"running", "stopped", "removed"}

    v = checker.check(h, env, params)
    if not lost:
        assert v == []
    else:
        assert {x["clause"] for x in v} == {"I3a"}, v
        (only,) = v
        (bad,) = [r for r in h if r["id"] in only["record_ids"]]
        assert bad["kind"] == "disk_read" and bad["machine"] == parent and bad["prefix_end"] == 2
