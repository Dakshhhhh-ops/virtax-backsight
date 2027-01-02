"""driver/driver.py against the 0.1.20 SDK's call shapes: its own deadline (the SDK takes no timeout), devices of a
machine from a point, the probe's disk, and the child's lineage handed to its guest service."""
import sys
import threading
import time
import types

import pytest

from driver.driver import Driver
from driver.phase_model import PhaseModel
from store.recorder import Recorder
from test_contract_e2e import FAKE_SDK, FakeCluster


@pytest.fixture(autouse=True)
def fake_sdk(monkeypatch):
    monkeypatch.setitem(sys.modules, "virtax", FAKE_SDK)


def driver(fake, bound_s=30.0, factory=None):
    T = fake.T if fake is not None else [100.0]
    rec = Recorder(clock=lambda: T[0])
    return Driver(factory or (lambda: fake), rec, image="img", bound_s=bound_s,
                  sleep=lambda s: T.__setitem__(0, T[0] + s)), rec


def ops_of(rec):
    return {r["op_id"]: r for r in rec.records if r["src"] == "driver"}


class Hanging(FakeCluster):
    """pause never answers until the client is closed, as a hung SDK wait; close() ends the call, as gRPC does."""

    def __init__(self, clock):
        super().__init__(clock)
        self.closed = threading.Event()
        self.machine.pause = self._pause

    def _pause(self, m, *, wait=False):
        self.closed.wait(5)
        raise ConnectionError("channel closed")

    def close(self):
        self.closed.set()


def test_a_hung_op_is_given_up_at_the_drivers_deadline_and_its_client_replaced():
    made = []

    def factory():
        made.append(Hanging([0.0]))
        return made[-1]

    d, rec = driver(None, bound_s=0.2, factory=factory)
    pm = PhaseModel(1)
    pm.apply("create")
    pm.apply("pause", "m0")
    t0 = time.monotonic()
    d.run({"ops": pm.ops})
    assert time.monotonic() - t0 < 3  # not the 5 s the call would have hung
    pause = ops_of(rec)["o1"]
    assert pause["status"] == "error:timeout"
    assert made[0].closed.is_set() and d.client is made[1]  # the hung client was closed and replaced


def test_deadline_is_the_checkers_bound():
    d, _ = driver(FakeCluster([0.0]), bound_s=30.0)
    assert d.op_bound({"op": "pause", "args": {}}) == 30.0
    assert d.op_bound({"op": "stop", "args": {"force": True}}) == 30.0
    assert d.op_bound({"op": "stop", "args": {}}) == 40.0  # virtax's default grace, 10 s
    assert d.op_bound({"op": "stop", "args": {"grace_s": 300}}) == 330.0


def test_preparation_is_bounded_by_its_own_bound_not_b():
    fake = FakeCluster([0.0])
    slow = threading.Event()
    real_oci = fake.image.oci

    def oci(*a, **k):  # a boot image whose pull outlasts B but not the preparation bound
        slow.wait(0.5)
        return real_oci(*a, **k)

    fake.image.oci = oci
    rec = Recorder(clock=lambda: fake.T[0])
    d = Driver(lambda: fake, rec, image="img", bound_s=0.2, prep_bound_s=5.0, sleep=lambda s: None)
    pm = PhaseModel(1)
    pm.apply("create")
    d.run({"ops": pm.ops})
    assert ops_of(rec)["o0"]["status"] == "ok"
    d = Driver(lambda: fake, Recorder(clock=lambda: fake.T[0]), image="img", bound_s=30.0, prep_bound_s=0.2,
               sleep=lambda s: None)
    with pytest.raises(RuntimeError, match="preparing create took longer than 0.2 s"):
        d.run({"ops": pm.ops})


def test_start_from_point_copies_every_frozen_disk_under_its_name_and_hands_over_the_lineage():
    fake = FakeCluster([0.0])
    d, rec = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create", data_disks=1, mount_at="/data")
    pm.apply("capture", "m0")
    pm.apply("start_from_point", point="p0")
    d.run({"ops": pm.ops})
    o = ops_of(rec)
    parent, child = o["o0"]["machine"], o["o2"]["machine"]
    assert o["o2"]["status"] == "ok" and child != parent
    want = {"eth0": None, "backsight": None, "data0": "/data"}
    for m in (parent, child):
        assert {x.name: getattr(x, "mount_at", None) for x in fake.devices_of[m]} == want
    assert not {x.disk for x in fake.devices_of[child] if hasattr(x, "disk")} & \
        {x.disk for x in fake.devices_of[parent] if hasattr(x, "disk")}
    assert fake.configured == [(child, "backsight", {"lineage": "L1"})]
    assert o["o2"]["args"]["lineage_config"] == "ok"


def test_a_failed_point_is_the_ops_outcome():
    fake = FakeCluster([0.0])
    d, rec = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create")
    pm.apply("capture", "m0")
    pm.apply("start_from_point", point="p0")
    real = fake.point.ready
    fake.point.ready = lambda p: _failed(real(p))
    d.run({"ops": pm.ops})
    assert ops_of(rec)["o2"]["status"] == "error:point_failed" and ops_of(rec)["o2"]["machine"] is None


def _failed(p):
    p.failed = "could not be kept"
    return p


def test_cleanup_also_removes_a_machine_that_never_got_a_symbol():
    fake = FakeCluster([0.0])
    d, rec = driver(fake)
    fake.labels["mch_leak"] = {"backsight-lineage": "L9"}  # a create given up at the deadline that arrived later
    fake.labels["mch_other"] = {}
    fake.phase["mch_leak"] = "running"
    d.cleanup()
    acted = {(r["op"], r["machine"]) for r in rec.records if r["src"] == "driver"}
    assert acted == {("stop", "mch_leak"), ("remove", "mch_leak")}


def test_cleanup_also_removes_a_point_whose_capture_was_given_up():
    """walk seed 18077818665282452066 (0.1.29): a capture given up at B became ready after a resume, and its 6 frozen
    disks stayed in the pool (I6c)."""
    fake = FakeCluster([0.0])
    d, rec = driver(fake)
    fake.labels["mch_a"] = {"backsight-lineage": "L1"}
    fake.labels["mch_b"] = {}
    fake.point_of.update({"pnt_leak": "mch_a", "pnt_other": "mch_b"})
    d.cleanup()
    acted = {(r["op"], r["point"]) for r in rec.records if r["src"] == "driver" and r["machine"] is None}
    assert acted == {("remove", "pnt_leak")}


def test_an_op_on_a_point_a_timed_out_capture_never_made_is_not_sent_and_the_trial_goes_on():
    """#1987 P (run 53160537408): a capture timed out, and the start from its point raised KeyError, voiding the trial."""
    fake = FakeCluster([0.0])
    d, rec = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create")
    pm.apply("capture", "m0")
    pm.apply("start_from_point", point="p0")
    pm.apply("stop", "m0", force=True)

    def hang(*a, **k):
        raise TimeoutError("no answer within 30 s")
    fake.machine.capture = hang
    d.run({"ops": pm.ops})
    ops = ops_of(rec)
    assert ops["o1"]["status"] == "error:timeout"
    assert ops["o2"]["status"] == "not_sent" and ops["o2"]["args"]["missing"] == ["p0"]
    assert ops["o2"]["machine"] is None and ops["o2"]["t_req"] == ops["o2"]["t_ack"]
    assert ops["o3"]["status"] == "ok"  # the machine that was made is still driven


def test_a_placement_beside_a_machine_never_made_is_not_sent():
    """on="same_as:m0" (#3073, #3140) when m0's create failed: recorded not_sent, not a KeyError that voids the trial."""
    fake = FakeCluster([0.0])
    d, rec = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create")
    pm.apply("create", on="same_as:m0")

    def hang(*a, **k):
        raise TimeoutError("no answer within 30 s")
    fake.machine.create = hang
    d.run({"ops": pm.ops})
    ops = ops_of(rec)
    assert ops["o0"]["status"] == "error:timeout"
    assert ops["o1"]["status"] == "not_sent" and ops["o1"]["args"]["missing"] == ["m0"]


def test_an_ok_create_records_the_probe_disk_size_for_i6b():
    """I6b compares the guest's `size` record with the API's size: the create must carry it, not only a grow."""
    from driver.driver import PROBE_DISK_BYTES
    fake = FakeCluster([0.0])
    d, rec = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create")
    d.run({"ops": pm.ops})
    assert ops_of(rec)["o0"]["args"]["disk_bytes"] == PROBE_DISK_BYTES


@pytest.mark.parametrize("grow_unready", ["lost", "refuse"])
def test_probe_grow_early_grows_the_probe_disk_while_it_is_made_and_records_what_virtax_answered(grow_unready):
    """#2847: the probe's disk is made from the trial image, grown before it is ready, then given to the machine. 0.1.25
    answers the grow with the new size (disk_bytes) and the made disk has the image's; 0.1.26 refuses the grow, and
    disk_bytes is the made size."""
    fake = FakeCluster([0.0])
    fake.grow_unready = grow_unready
    d, rec = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create", probe_grow_early=2 << 30)
    d.run({"ops": pm.ops})
    o0 = ops_of(rec)["o0"]
    g = o0["args"]["probe_grow"]
    assert o0["status"] == "ok" and g["asked_ready"] is False and g["made_size"] == fake.image_size
    if grow_unready == "lost":
        assert g["status"] == "ok" and g["answered"] == 2 << 30 and g["answer_ready"] is False
        assert o0["args"]["disk_bytes"] == 2 << 30
    else:
        assert g["status"] == "error:VirtaxError" and g["answered"] is None
        assert o0["args"]["disk_bytes"] == fake.image_size
    probe = fake.devices_of[o0["machine"]][1]
    assert probe.name == "backsight" and probe.disk in fake.made and d.ids["dm0.backsight"] == probe.disk


def test_a_create_without_probe_grow_early_makes_no_image_disk_and_records_no_probe_grow():
    from driver.driver import PROBE_DISK_BYTES
    fake = FakeCluster([0.0])
    d, rec = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create")
    d.run({"ops": pm.ops})
    o0 = ops_of(rec)["o0"]
    assert not fake.made and "probe_grow" not in o0["args"] and o0["args"]["disk_bytes"] == PROBE_DISK_BYTES


def _two_points_then_start(fake, **start_args):
    d, rec = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create", data_disks=1)
    pm.apply("capture", "m0")
    pm.apply("capture", "m0", after_s=10.0)
    pm.apply("start_from_point", point="p1", **start_args)
    d.run({"ops": pm.ops})
    return d, ops_of(rec)


def _sources(fake, m):
    """{block name: the disk its copy was made from} of machine m, the boot included."""
    return {x.name: fake.copied_from[x.disk] for x in fake.devices_of[m] if hasattr(x, "disk")}


def test_probe_disk_from_gives_the_probe_a_copy_of_the_earlier_points_disk_and_every_other_block_the_points_own():
    """#2088: on 0.1.21 the start is answered ok over the earlier point's `backsight` disk; on 0.1.22 it is refused
    (point_disks = "own"), an outcome recorded as the op's status."""
    fake = FakeCluster([0.0])
    _, o = _two_points_then_start(fake, probe_disk_from="p0")
    p0, p1 = (fake.points[o[k]["point"]] for k in ("o1", "o2"))
    own = {x.name: x.disk for x in p1.disks}
    child = o["o3"]["machine"]
    assert o["o3"]["status"] == "ok" and o["o3"]["args"]["probe_disk_from"] == "p0"
    assert _sources(fake, child) == {**{n: own[n] for n in ("data0",)},
                                     "backsight": next(x.disk for x in p0.disks if x.name == "backsight")}
    assert _sources(fake, child)["backsight"] != own["backsight"]
    fake = FakeCluster([0.0])
    fake.point_disks = "own"
    _, o = _two_points_then_start(fake, probe_disk_from="p0")
    assert o["o3"]["status"] == "error:VirtaxError" and o["o3"]["machine"] is None


def test_probe_disk_from_names_the_earlier_point_as_a_need():
    from driver.driver import needs
    pm = PhaseModel(1)
    pm.apply("create")
    pm.apply("capture", "m0")
    pm.apply("capture", "m0")
    plain = pm.apply("start_from_point", point="p1")
    wrong = pm.apply("start_from_point", point="p1", probe_disk_from="p0")
    assert needs(plain) == ["p1"] and needs(wrong) == ["p1", "p0"]


def test_a_start_from_point_without_probe_disk_from_is_made_over_the_points_own_disks_only():
    fake = FakeCluster([0.0])
    fake.point_disks = "own"  # 0.1.22 takes it: every block, the boot included, is a copy of the point's own disk
    _, o = _two_points_then_start(fake)
    p1 = fake.points[o["o2"]["point"]]
    assert o["o3"]["status"] == "ok" and "probe_disk_from" not in o["o3"]["args"]
    assert _sources(fake, o["o3"]["machine"]) == {x.name: x.disk for x in p1.disks if x.name != "boot"}
    assert fake.copied_from[fake.start_of[o["o3"]["machine"]]] == next(x.disk for x in p1.disks if x.name == "boot")


def test_most_memory_creates_the_machine_with_most_and_a_create_without_it_gives_none():
    """#2027: `most` is given only by a create with args.most_memory; no other create gives it, as before."""
    fake = FakeCluster([0.0])
    d, rec = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create", cpus=1, memory=256 << 20, most_memory=2 << 30)
    pm.apply("create", cpus=1, memory=256 << 20)
    d.run({"ops": pm.ops})
    o = ops_of(rec)
    most = fake.most_of[o["o0"]["machine"]]
    assert type(most).__name__ == "MostGiven" and (most.memory, most.cpus) == (2 << 30, None)
    assert fake.most_of[o["o1"]["machine"]] is None and "most_memory" not in o["o1"]["args"]
    assert o["o0"]["status"] == o["o1"]["status"] == "ok"


def test_an_op_naming_a_symbol_no_op_tried_to_make_is_a_schedule_error():
    fake = FakeCluster([0.0])
    d, rec = driver(fake)
    with pytest.raises(RuntimeError, match="no earlier op made"):
        d.run({"ops": [{"op_id": "o0", "op": "pause", "machine": "m9", "point": None, "args": {}}]})


def test_every_disk_the_driver_makes_carries_its_label():
    from driver.driver import DISK_LABEL
    fake = FakeCluster([0.0])
    d, _ = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create", data_disks=1, mount_at="/data")
    pm.apply("capture", "m0")
    pm.apply("start_from_point", point="p0")
    d.run({"ops": pm.ops})
    assert fake.disk_labels and all(lab == DISK_LABEL for lab in fake.disk_labels.values())


def test_cleanup_removes_a_disk_whose_making_was_given_up():
    """A boot disk still pulling its image when its create's preparation hit B has no symbol; left behind, it became
    ready in the next trial and moved that trial's pool use off its baseline (I6c, held-out #1987 on 0.1.23)."""
    from driver.driver import DISK_LABEL
    fake = FakeCluster([0.0])
    d, _ = driver(fake)
    pm = PhaseModel(1)
    pm.apply("create")
    d.run({"ops": pm.ops})
    orphan = fake._disk_create(1 << 30, name="backsight-m1-boot", labels=DISK_LABEL).id
    d.cleanup()
    assert orphan in fake.disks_removed and orphan not in fake.disk_labels
    assert len(fake.disks_removed) == len(set(fake.disks_removed))  # a symbol's disk is not removed twice


class Resizing(FakeCluster):
    """resize as the 0.1.25 and 0.1.26 SDKs have it (machine.resize(m, *, cpus=None, memory=None) -> Placed): the answer
    is the record as the change left it, the size asked; machine.get later gives `kept`, the record once the worker
    amended it (0.1.26), or raises `get_error`."""

    def __init__(self, clock, kept, get_error=None):
        super().__init__(clock)
        self.kept, self.get_error, self.resized = kept, get_error, []
        self.machine.resize = self._resize
        self.machine.get = self._get

    def _resize(self, m, *, cpus=None, memory=None):
        self._tick()
        self.resized.append((m, cpus, memory))
        return types.SimpleNamespace(id=m, shape=types.SimpleNamespace(cpus=cpus or 1, memory=memory))

    def _get(self, m):
        self._tick()
        if self.get_error:
            raise self.get_error
        return types.SimpleNamespace(id=m, shape=types.SimpleNamespace(cpus=1, memory=self.kept))


def _resize_schedule():
    pm = PhaseModel(1)
    pm.apply("create", cpus=1, memory=1280 << 20)
    pm.apply("resize", "m0", memory=256 << 20, read_after_s=35)
    return pm.ops


def test_a_resize_records_the_size_asked_the_answer_and_the_record_read_later():
    fake = Resizing([0.0], kept=1280 << 20)
    d, rec = driver(fake)
    d.run({"ops": _resize_schedule()})
    r = ops_of(rec)["o1"]
    assert fake.resized == [("mch_0", None, 256 << 20)]  # memory only: cpus is not sent when not asked
    assert r["status"] == "ok" and r["machine"] == "mch_0"
    a = r["args"]
    assert (a["memory"], a["answered_memory"], a["read_memory"]) == (256 << 20, 256 << 20, 1280 << 20)
    assert a["t_read"] - r["t_ack"] >= 35 and r["t_ack"] - r["t_req"] < 1  # the read is not part of the op


def test_a_failed_read_after_a_resize_is_an_outcome():
    fake = Resizing([0.0], kept=None, get_error=FAKE_SDK.VirtaxError("gone"))
    d, rec = driver(fake)
    d.run({"ops": _resize_schedule()})
    a = ops_of(rec)["o1"]["args"]
    assert a["read_status"] == "error:VirtaxError" and "read_memory" not in a and "t_read" not in a
