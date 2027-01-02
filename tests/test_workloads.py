"""Row workloads against their issues' reproductions (driver/workloads/r<row>.py): the op sequence, the waits and the
fault plan each issue needs, and the driver behaviour they rely on (a plug's disk made before the trial's first op, a grow
of the probe's disk recorded with its size, a fault keyed to the cleanup's first op still fired after cancel)."""
import os
import sys
import types

import pytest

from driver.driver import PROBE_DISK_BYTES, Driver
from driver.generator import generate
from driver.workloads import r2847b, r1992, r2027, r2088, r2099, r2398, r246, r2847, r2051, r2726, r2869, r3052
from nemesis.triggers import Triggers
from store.recorder import Recorder
from test_contract_e2e import FAKE_SDK, FakeCluster

SEEDS = range(20)
PREREG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prereg")


@pytest.fixture(autouse=True)
def fake_sdk(monkeypatch):
    monkeypatch.setitem(sys.modules, "virtax", FAKE_SDK)


class Plugging(FakeCluster):
    """FakeCluster with plug and grow, logging the order of the calls the driver makes."""

    def __init__(self, clock):
        super().__init__(clock)
        self.calls = []
        create = self.disk.create
        self.disk.create = lambda size, **kw: (self.calls.append(("disk.create", size)), create(size, **kw))[1]
        self.disk.grow = lambda d, size: (self._tick(), self.calls.append(("disk.grow", d, size)))[1]
        self.machine.plug = lambda m, dev: (self._tick(), self.calls.append(("machine.plug", dev.name)))[1]
        capture = self.machine.capture
        self.machine.capture = lambda m, *, wait=False, **kw: (self.calls.append(("capture", wait)),
                                                               capture(m, wait=wait, **kw))[1]


def run(fake, ops):
    rec = Recorder(clock=lambda: fake.T[0])
    d = Driver(lambda: fake, rec, image="img", bound_s=30.0, sleep=lambda s: fake.T.__setitem__(0, fake.T[0] + s))
    d.run({"ops": ops})
    return d, rec, {r["op_id"]: r for r in rec.records if r["src"] == "driver"}


@pytest.mark.parametrize("seed", SEEDS)
def test_2058_two_captures_not_waited_for_then_a_plug_at_once(seed):
    ops = generate(seed, "2058")["ops"]
    assert [o["op"] for o in ops] == ["create", "capture", "capture", "plug", "start_from_point", "start_from_point"]
    assert [o["args"].get("wait") for o in ops[1:3]] == [False, False]  # `vx machine capture` does not wait
    assert ops[3]["args"]["after_s"] <= 0.3 and ops[3]["args"]["name"] == "extra"
    assert [o["point"] for o in ops[4:]] == ["p1", "p0"]  # P2 first, P1 the issue's control


def test_2058_the_plugs_disk_is_made_before_the_trials_first_op():
    fake = Plugging([0.0])
    _, _, o = run(fake, generate(0, "2058")["ops"])
    # the plug's disk first, then the machine's probe disk, then the captures and the plug with nothing between
    assert fake.calls == [("disk.create", 64 << 20), ("disk.create", PROBE_DISK_BYTES), ("capture", False),
                          ("capture", False), ("machine.plug", "extra")]
    assert o["o3"]["t_req"] - o["o2"]["t_ack"] <= o["o3"]["args"]["after_s"] + 1e-9
    assert o["o3"]["t_ack"] - o["o3"]["t_req"] < 0.015 and o["o3"]["status"] == "ok"


@pytest.mark.parametrize("seed", SEEDS)
def test_2051_the_held_file_is_let_go_inside_B(seed):
    ops = generate(seed, "2051")["ops"]
    unplug = [o for o in ops if o["op"] == "unplug"]
    assert unplug and all(o["args"]["exec_before"] == [r2051.HOLD_OPEN] for o in unplug)
    assert "/data/" in r2051.HOLD_OPEN and r2051.HOLD_OPEN.endswith("& sleep 1")  # 1 s before the unplug, as the issue
    assert 0 < r2051.HOLD_S < 30  # F's hibernation waits for the disk to be let go; it must end inside B
    for i, o in enumerate(ops):
        if o["op"] == "unplug":
            assert ops[i + 1]["op"] == "hibernate" and ops[i + 1]["args"]["after_s"] <= 0.2


@pytest.mark.parametrize("seed", SEEDS)
def test_1987_the_64th_capture_sits_refused_for_20s(seed):
    ops = generate(seed, "1987")["ops"]
    removes = [o for o in ops if o["op"] == "remove" and o["machine"] is None]
    assert len(removes) == 63 and removes[0]["args"]["after_s"] == 20
    assert all("after_s" not in o["args"] for o in removes[1:])
    i = ops.index(removes[0])
    assert ops[i - 1]["op"] == "capture" and ops[i - 1]["args"]["wait"] is False


def test_2726_dd_writes_the_data_disk_by_serial_and_storage_is_restarted_before_cleanup():
    s = generate(0, "2726")
    assert "/dev/vdb" not in r2726.DD and "grep -lx data0 /sys/block/*/serial" in r2726.DD
    assert s["ops"][0]["args"]["disks"] == {"data0": "d0"}
    assert s["faults"] == [{"fault": "restart", "target": "virtax-storage",
                            "trigger": {"on": "op_start", "op_id": "c0", "delay_s": 0}}]


def test_2726_a_fault_keyed_to_the_cleanups_first_op_fires_after_the_trial_is_cancelled():
    fake = FakeCluster([0.0])
    rec = Recorder(clock=lambda: fake.T[0])
    fired = []
    faults = types.SimpleNamespace(fire=lambda spec, seen: fired.append((spec["target"], seen["op_id"])))
    trig = Triggers(generate(0, "2726")["faults"], faults, rec)
    d = Driver(lambda: fake, rec, image="img", bound_s=30.0, sleep=lambda s: None)
    d.run({"ops": generate(0, "2726")["ops"][:1]})  # the create; the row's stop needs a guest
    trig.cancel()  # runner.py: the trial's faults end before settled and cleanup
    assert fired == []
    d.cleanup()
    assert fired == [("virtax-storage", "c0")]
    c0 = next(r for r in rec.records if r.get("op_id") == "c0")
    assert (c0["op"], c0["args"]["force"], c0["args"]["sym"]["machine"]) == ("stop", True, "m0")


@pytest.mark.parametrize("seed", SEEDS)
def test_2821_the_probe_disk_is_grown_as_storage_is_killed(seed):
    s = generate(seed, "2821")
    grow = next(o for o in s["ops"] if o["op"] == "grow")
    assert grow["machine"] == "m0" and grow["args"]["disk"] == "dm0.backsight"
    assert grow["args"]["size"] > PROBE_DISK_BYTES
    assert s["faults"] == [{"fault": "kill", "target": "virtax-storage",
                            "trigger": {"on": "op_start", "op_id": grow["op_id"], "delay_s": 0}}]


def test_2821_a_probe_disk_grow_records_its_size_and_a_data_disk_grow_does_not():
    fake = Plugging([0.0])
    ops = generate(0, "2821")["ops"]
    _, _, o = run(fake, ops)
    grow = next(r for r in o.values() if r["op"] == "grow")
    assert grow["args"]["disk_bytes"] == grow["args"]["size"] and grow["machine"] == "mch_0"
    fake2 = Plugging([0.0])
    from driver.phase_model import PhaseModel
    pm = PhaseModel(1)
    pm.apply("create", data_disks=1)
    pm.apply("grow", disk="d0", size=2 << 30)
    _, _, o2 = run(fake2, pm.ops)
    assert "disk_bytes" not in o2["o1"]["args"]


def test_a_child_inherits_its_points_probe_disk_size():
    from driver.phase_model import PhaseModel
    pm = PhaseModel(1)
    pm.apply("create")
    pm.apply("grow", disk=pm.probe_disk("m0"), size=PROBE_DISK_BYTES * 2)
    pm.apply("capture", "m0")
    pm.apply("start_from_point", point="p0")
    assert pm.probe_disks == {"dm0.backsight": PROBE_DISK_BYTES * 2, "dm1.backsight": PROBE_DISK_BYTES * 2}
    pm.apply("stop", "m1", force=True)
    pm.apply("remove", "m1")
    assert "dm1.backsight" not in pm.probe_disks


@pytest.mark.parametrize("seed", SEEDS)
def test_3052_a_capture_not_waited_for_once_the_disk_waits_for_room_then_the_point_stays_wanted(seed):
    s = generate(seed, "3052")
    create, capture, remove = s["ops"]
    assert (create["op"], create["args"]["disks"]) == ("create", {"data0": "d0"}) and s["faults"] == []
    assert create["args"]["disk_size"] == r3052.DATA_DISK and r3052.INSTALL_ENV == {"POOL_SIZE": "8GiB"}
    assert "grep -lx data0 /sys/block/*/serial" in r3052.DD and "/dev/vdb" not in r3052.DD
    a = capture["args"]
    assert (capture["op"], capture["machine"], a["wait"]) == ("capture", "m0", False)
    assert a["exec_before"] == [r3052.DD] and a["until_waiting"] == "room in the pool"
    assert (remove["op"], remove["machine"], remove["point"]) == ("remove", None, capture["point"])
    # the capture stays wanted past the hold I6d excuses (B = 30 s), by more than tau_frozen
    import yaml
    from store.history import exploratory_params
    B = yaml.safe_load(open(os.path.join(PREREG, "prereg.yaml"), encoding="utf-8"))["B"]
    assert remove["args"]["after_s"] - B > 2 * exploratory_params()["tau_frozen"]


@pytest.mark.parametrize("seed", SEEDS)
def test_246_a_hibernated_machine_captured_twice_copied_then_woken_late(seed):
    s = generate(seed, "246")
    assert [(o["op"], o["machine"]) for o in s["ops"]] == [
        ("create", "m0"), ("hibernate", "m0"), ("capture", "m0"), ("start_from_point", "m1"), ("capture", "m0"),
        ("wake", "m0")] and s["faults"] == []
    create, hib, cap1, sfp, cap2, wake = s["ops"]
    assert all(o["args"].get("wait", True) is not False for o in s["ops"])  # I6e judges a waited hibernate from its ack
    assert cap1["args"]["after_s"] >= r246.CAPTURE_AFTER_S[0]  # past "a worker has not let the disk go yet"
    assert sfp["point"] == cap1["point"] != cap2["point"]
    assert wake["args"]["after_s"] == r246.HOLD_S >= 10  # hundreds of heartbeats if a capture woke it (pi = 20 ms)


def test_246_is_a_promise_row_with_no_release_to_compare():
    import yaml
    from matrix import runner
    x = {r["row"]: r for r in yaml.safe_load(open(os.path.join(PREREG, "exploratory.yaml"), encoding="utf-8"))["rows"]}
    gt = {r["row"] for r in yaml.safe_load(open(os.path.join(PREREG, "ground_truth.yaml"), encoding="utf-8"))["rows"]}
    assert "#246" in x and "#246" not in gt
    assert (x["#246"]["P"], x["#246"]["F"], x["#246"]["arm"], x["#246"]["clause"]) == (r246.P, r246.F, "A0", r246.CLAUSE)
    with pytest.raises(ValueError, match="no P/F release"):
        runner.releases_of({}, "246")


def test_3052_is_an_exploratory_row_not_a_ground_truth_one():
    import yaml
    x = {r["row"]: r for r in yaml.safe_load(open(os.path.join(PREREG, "exploratory.yaml"), encoding="utf-8"))["rows"]}
    gt = {r["row"] for r in yaml.safe_load(open(os.path.join(PREREG, "ground_truth.yaml"), encoding="utf-8"))["rows"]}
    assert "#3052" in x and "#3052" not in gt
    assert (x["#3052"]["P"], x["#3052"]["F"], x["#3052"]["clause"]) == (r3052.P, r3052.F, r3052.CLAUSE) == ("0.1.26", "0.1.27", "I6d")


@pytest.mark.parametrize("seed", SEEDS)
def test_2869_a_machine_without_most_holding_500_mib_is_shrunk_once_and_its_record_read_after_B(seed):
    import yaml
    s = generate(seed, "2869")
    create, resize = s["ops"]
    assert create["op"] == "create" and "most" not in create["args"]  # the driver never gives `most` either
    assert (create["args"]["cpus"], create["args"]["memory"]) == (1, 1280 << 20)
    assert resize["op"] == "resize" and resize["machine"] == "m0" and resize["args"]["memory"] == 256 << 20
    assert resize["args"]["exec_before"] == [r2869.HELD] and "/dev/shm" in r2869.HELD and "count=500" in r2869.HELD
    B = yaml.safe_load(open(os.path.join(PREREG, "prereg.yaml"), encoding="utf-8"))["B"]
    assert resize["args"]["read_after_s"] > B  # I6g judges only a read at least B after the answer


def test_2869_is_an_exploratory_row_not_a_ground_truth_one():
    import yaml
    from matrix import runner
    x = {r["row"]: r for r in yaml.safe_load(open(os.path.join(PREREG, "exploratory.yaml"), encoding="utf-8"))["rows"]}
    gt = {r["row"] for r in yaml.safe_load(open(os.path.join(PREREG, "ground_truth.yaml"), encoding="utf-8"))["rows"]}
    assert "#2869" in x and "#2869" not in gt
    assert (x["#2869"]["P"], x["#2869"]["F"], x["#2869"]["clause"]) == (r2869.P, r2869.F, r2869.CLAUSE) == ("0.1.25", "0.1.26", "I6g")
    assert runner.releases_of({}, "2869") == {"P": "0.1.25", "F": "0.1.26"}


@pytest.mark.parametrize("seed", SEEDS)
def test_1992_is_2726s_trigger_on_its_own_releases(seed):
    assert [(o["op"], o["args"]) for o in generate(seed, "1992")["ops"]] == \
           [(o["op"], o["args"]) for o in generate(seed, "2726")["ops"]]
    assert r1992.INSTALL_ENV == r2726.INSTALL_ENV and r1992.CLEANUP_FIRST_OP == r2726.CLEANUP_FIRST_OP
    stop = generate(seed, "1992")["ops"][1]
    assert stop["op"] == "stop" and stop["args"]["force"] is True and stop["args"]["until_waiting"] == "room in the pool"


@pytest.mark.parametrize("seed", SEEDS)
def test_2099_pauses_plugs_then_hibernates_and_wakes(seed):
    ops = generate(seed, "2099")["ops"]
    assert [o["op"] for o in ops] == ["create", "pause", "plug", "hibernate", "wake"]
    assert {o["machine"] for o in ops} == {"m0"}
    assert ops[2]["args"]["disk_size"] == 1 << 30


@pytest.mark.parametrize("mod", [r1992, r2099, r2398, r2847, r2847b, r2088, r2027])
def test_1992_and_2099_are_exploratory_rows_with_a_fixed_n(mod):
    import yaml
    from matrix import runner
    x = {r["row"]: r for r in yaml.safe_load(open(os.path.join(PREREG, "exploratory.yaml"), encoding="utf-8"))["rows"]}
    gt = {r["row"] for r in yaml.safe_load(open(os.path.join(PREREG, "ground_truth.yaml"), encoding="utf-8"))["rows"]}
    row = "#" + mod.ROW
    assert row in x and row not in gt
    assert (x[row]["P"], x[row]["F"], x[row]["clause"], x[row]["n_per_arm"]) == (mod.P, mod.F, mod.CLAUSE, 30)
    assert runner.releases_of({}, mod.ROW) == {"P": mod.P, "F": mod.F}


@pytest.mark.parametrize("seed", SEEDS)
def test_2398_each_copy_is_started_from_a_point_of_the_one_before(seed):
    ops = generate(seed, "2398")["ops"]
    caps = [o for o in ops if o["op"] == "capture"]
    starts = [o for o in ops if o["op"] == "start_from_point"]
    assert ops[0]["op"] == "create" and len(caps) == len(starts) == r2398.DEPTH == 65
    assert [s["point"] for s in starts] == [c["point"] for c in caps]
    assert [c["machine"] for c in caps[1:]] == [s["machine"] for s in starts[:-1]]  # each capture is of the newest copy
    removed = [o["point"] for o in ops if o["op"] == "remove" and o.get("point")]
    assert removed == [c["point"] for c in caps[:-1]][:len(removed)] and len(removed) == 64


def test_the_random_walk_never_resizes():
    from driver.phase_model import WALK_EXCLUDED, PhaseModel
    assert WALK_EXCLUDED == ("resize",)
    pm = PhaseModel(1)
    pm.apply("create")
    assert ("resize", "m0") not in pm.legal_ops() and pm.legal("resize", "m0")


# virtax's signal names (cluster/src/apply.rs SIGNALS and a_signal, v0.1.28): no SIG prefix; RTMIN+n / RTMAX-n too
VIRTAX_SIGNALS = {"HUP", "INT", "QUIT", "ILL", "TRAP", "ABRT", "IOT", "BUS", "FPE", "KILL", "USR1", "SEGV", "USR2",
                  "PIPE", "ALRM", "TERM", "STKFLT", "CHLD", "CONT", "STOP", "TSTP", "TTIN", "TTOU", "URG", "XCPU",
                  "XFSZ", "VTALRM", "PROF", "WINCH", "IO", "PWR", "SYS"}


@pytest.mark.parametrize("row", ["2058", "2051", "2980", "2447", "1987", "2726", "2821", "2979", "3073", "3140", "3052",
                                 "246", "2869", "1992", "2099", "1935", "2398", "2847", "2088", "2027", "walk",
                                 "walkf", "storehang", "2847b", "storehang2"])
def test_every_stop_signal_a_workload_asks_is_one_virtax_names(row):
    """#3140 asked SIGWINCH, which virtax refuses as NotASignal: all ten calibration trials died at their first create."""
    import re
    for seed in SEEDS:
        for o in generate(seed, row)["ops"]:
            sig = o["args"].get("stop_signal")
            assert sig is None or sig in VIRTAX_SIGNALS or re.fullmatch(r"RTM(IN\+|AX-)([1-9]|[12][0-9]|30)|RTMIN|RTMAX", sig), (row, sig)


def test_every_row_with_a_workload_has_a_reach_predicate():
    """Here, not in tests/test_reach.py: it reads driver/workloads, which the in-browser test run does not bundle."""
    from checker import reach
    from driver.workloads import ROWS
    wl = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "driver", "workloads")
    files = {f[1:-3] for f in os.listdir(wl) if f.startswith("r") and f.endswith(".py")}
    from driver.workloads import workload
    with_clause = {r for r in ROWS if workload(r).CLAUSE}  # the blind walks (rwalk.py, rwalkf.py) and storehang(2) have no clause, so no precondition
    assert files == set(ROWS) and with_clause == set(ROWS) - {"walk", "walkf", "storehang", "storehang2"} and {f"#{r}" for r in with_clause} <= set(reach.ROWS)


def test_the_blind_walk_is_40_legal_ops_with_no_faults_and_a_stable_hash():
    from driver.workloads import rwalk
    for seed in SEEDS:
        s = generate(seed, "walk")
        assert len(s["ops"]) == rwalk.N_OPS and s["faults"] == [] and generate(seed, "walk")["schedule_hash"] == s["schedule_hash"]
    assert generate(SEEDS[0], "walk")["schedule_hash"] != generate(SEEDS[0])["schedule_hash"]  # its own stream, not "generic"


@pytest.mark.parametrize("seed", SEEDS)
def test_the_faulted_walk_is_40_legal_ops_plus_2_to_4_storage_faults_between_them(seed):
    from driver.generator import MAX_LIVE, nemesis_plan
    from driver.workloads import rwalkf
    from test_generator import replay_legal
    s = generate(seed, "walkf")
    assert len(s["ops"]) == rwalkf.N_OPS and len(replay_legal(s).machines) <= MAX_LIVE
    assert not {o["op"] for o in s["ops"]} & {"resize", "move", "back"}
    *drawn, last = s["faults"]
    assert last == {"fault": "restart", "target": "virtax-storage",
                    "trigger": {"on": "op_start", "op_id": r2726.CLEANUP_FIRST_OP, "delay_s": 0}}
    assert 2 <= len(drawn) <= 4
    assert all(f["fault"] in ("kill", "restart") and f["target"] == "virtax-storage" for f in drawn)
    at = [int(f["trigger"]["op_id"][1:]) for f in drawn]
    assert at == sorted(set(at)) and all(1 <= k < rwalkf.N_OPS for k in at)  # each before a distinct walk op, never the first
    assert all(f["trigger"]["on"] == "op_start" and f["trigger"]["delay_s"] == 0 for f in drawn)
    assert not any(a["fault"] == b["fault"] == "kill" for a, b in zip(drawn, drawn[1:]))  # no kill while the unit restarts
    again = generate(seed, "walkf")
    assert again["ops"] == s["ops"] and again["faults"] == s["faults"] and again["schedule_hash"] == s["schedule_hash"]
    assert nemesis_plan(s, "CAL", 90) == s["faults"] and nemesis_plan(s, "A0", 90) == []  # why it runs as CAL


def test_the_faulted_walk_draws_both_kinds_and_every_count():
    drawn = [generate(seed, "walkf")["faults"][:-1] for seed in range(200)]
    assert {len(d) for d in drawn} == {2, 3, 4} and {f["fault"] for d in drawn for f in d} == {"kill", "restart"}
    assert len({generate(seed, "walkf")["schedule_hash"] for seed in SEEDS}) == len(SEEDS)


def test_adding_the_faulted_walk_changes_no_other_rows_schedule():
    """tests/fixtures/schedule_hashes.json: every row's hash at seeds 0, 1 and 7, taken before rwalkf.py existed; rows
    added since (walkf, 2847, 2088, 2027, storehang, 2847b, storehang2) are not in it, so adding them changed no earlier row's schedule."""
    import json
    from driver.workloads import ROWS
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "schedule_hashes.json"), encoding="utf-8") as f:
        before = json.load(f)
    assert set(before) == set(ROWS) - {"walkf", "2847", "2088", "2027", "storehang", "2847b", "storehang2"}
    assert {r: [generate(s, r)["schedule_hash"] for s in (0, 1, 7)] for r in before} == before


def test_walkf_is_an_exploratory_walk_row_run_with_its_faults():
    import yaml
    x = {r["row"]: r for r in yaml.safe_load(open(os.path.join(PREREG, "exploratory.yaml"), encoding="utf-8"))["rows"]}
    w = x["walkf"]
    assert (w["kind"], w["arm"], w["release"], w["n_per_arm"], w["clause"], w["P"], w["F"]) == \
           ("walk", "CAL", "0.1.29", 30, None, None, None)
    assert w["prediction"] == "docs/walkf.md" and w["where"] == "single_node"


def test_storehang_is_one_schedule_of_three_probes_each_with_a_restart_of_its_own():
    from driver.generator import nemesis_plan
    from driver.workloads import rstorehang as R
    s = generate(0, "storehang")
    assert [(o["op_id"], o["op"], o["machine"], o["args"].get("after_s")) for o in s["ops"]] == [
        ("o0", "create", "m0", None), ("o1", "create", "m1", None), ("o2", "create", "m2", None),
        ("o3", "pause", "m1", 44), ("o4", "hibernate", "m1", 5), ("o5", "pause", "m2", 5), ("o6", "capture", "m2", 20),
        ("o7", "pause", "m0", 5), ("o8", "hibernate", "m0", 5)]
    assert {o["args"]["disks"] == {} for o in s["ops"][:3]} == {True}  # the three probes are made alike
    keyed = [(f["fault"], f["target"], f["trigger"]["on"], f["trigger"]["op_id"], f["trigger"]["delay_s"]) for f in s["faults"]]
    assert keyed == [("restart", "virtax-storage", "op_start", op, d)
                     for op, d in (("o2", 10), ("o5", 5), ("o8", 0), (r2726.CLEANUP_FIRST_OP, 0))]
    assert all(generate(seed, "storehang") == {**s, "seed": seed} for seed in SEEDS)  # the seed changes nothing
    assert nemesis_plan(s, "CAL", 90) == s["faults"] and nemesis_plan(s, "A0", 90) == []  # why it runs as CAL
    assert (R.E, R.L, R.PZ) == ("m0", "m1", "m2")


class Pausing(FakeCluster):
    """FakeCluster with pause and hibernate; creates take create_s each."""

    def __init__(self, clock, create_s):
        super().__init__(clock)
        create = self.machine.create
        self.machine.create = lambda *a, **kw: (self.T.__setitem__(0, self.T[0] + create_s), create(*a, **kw))[1]
        for op, to in (("pause", "paused"), ("hibernate", "hibernated")):
            setattr(self.machine, op, lambda m, *, wait=False, to=to: (self._tick(), self._phase(m, to))[1])


@pytest.mark.parametrize("create_s", [0.01, 1.1, 2.5])  # walkf's creates: 1.1 s median, 2.5 s at most
def test_storehang_asks_each_probe_at_its_gap_from_its_own_restart(create_s):
    """The restarts fire where the plan keys them (their op's op_start plus delay_s, nemesis/triggers.py), against
    the driver's own waits: E ~0 s after its restart (plus systemctl's ~1 s on a runner), L paused ~35 s and hibernated
    ~40 s after its restart, Pz ~15 s, E and Pz paused before theirs, and every probe asked before the next one fires."""
    from report import storehang
    fake = Pausing([0.0], create_s)
    rec = Recorder(clock=lambda: fake.T[0])
    s = generate(0, "storehang")
    fires = []
    rec.subscribe(lambda m: fires.extend(
        (m["op_id"], m["t"] + f["trigger"]["delay_s"]) for f in s["faults"]
        if m.get("signal") == "op_start" and f["trigger"]["op_id"] == m["op_id"]))
    d = Driver(lambda: fake, rec, image="img", bound_s=30.0, sleep=lambda x: fake.T.__setitem__(0, fake.T[0] + x))
    d.run(s)
    at = dict(fires)
    o = {r["op_id"]: r for r in rec.records if r["src"] == "driver"}
    assert all(r["status"] == "ok" for r in o.values())
    gap = {p: o[op]["t_req"] - at[key] for p, (op, key, _) in storehang.ROWS["storehang"]["probes"].items()}
    assert gap["E"] == 0 and 39 <= gap["L"] <= 42 and 14.9 <= gap["Pz"] <= 15.5
    assert 34 <= o["o3"]["t_req"] - at["o2"] <= 37  # L paused ~35 s after R_L: running at it, never paused across it
    assert o["o5"]["t_ack"] < at["o5"] < o["o6"]["t_req"]  # Pz paused before R_P, captured after it
    assert o["o7"]["t_ack"] < at["o8"] and o["o7"]["t_req"] > o["o6"]["t_ack"]  # E paused after Pz's capture, before R_E
    assert o["o4"]["t_ack"] < at["o5"] and o["o6"]["t_ack"] < at["o8"]  # each probe answered before the next restart
    assert o["o2"]["t_ack"] < at["o2"]  # all three made before R_L


def test_storehang2_is_one_schedule_of_the_other_two_cells_each_with_a_restart_of_its_own():
    from driver.generator import nemesis_plan
    s = generate(0, "storehang2")
    assert [(o["op_id"], o["op"], o["machine"], o["args"].get("after_s")) for o in s["ops"]] == [
        ("o0", "create", "m0", None), ("o1", "create", "m1", None), ("o2", "hibernate", "m0", 10),
        ("o3", "pause", "m1", 5), ("o4", "hibernate", "m1", 45)]
    assert [o["args"] for o in s["ops"][:2]] == [o["args"] for o in generate(0, "storehang")["ops"][:2]]  # storehang's create
    keyed = [(f["fault"], f["target"], f["trigger"]["on"], f["trigger"]["op_id"], f["trigger"]["delay_s"]) for f in s["faults"]]
    assert keyed == [("restart", "virtax-storage", "op_start", op, d) for op, d in (("o2", 0), ("o3", 5), (r2726.CLEANUP_FIRST_OP, 0))]
    assert all(generate(seed, "storehang2") == {**s, "seed": seed} for seed in SEEDS)
    assert nemesis_plan(s, "CAL", 90) == s["faults"] and nemesis_plan(s, "A0", 90) == []


@pytest.mark.parametrize("create_s", [0.01, 1.1, 2.5])
def test_storehang2_asks_r1_early_while_running_and_p40_late_while_paused(create_s):
    from report import storehang
    fake = Pausing([0.0], create_s)
    rec = Recorder(clock=lambda: fake.T[0])
    s = generate(0, "storehang2")
    fires = []
    rec.subscribe(lambda m: fires.extend(
        (m["op_id"], m["t"] + f["trigger"]["delay_s"]) for f in s["faults"]
        if m.get("signal") == "op_start" and f["trigger"]["op_id"] == m["op_id"]))
    Driver(lambda: fake, rec, image="img", bound_s=30.0, sleep=lambda x: fake.T.__setitem__(0, fake.T[0] + x)).run(s)
    at = dict(fires)
    o = {r["op_id"]: r for r in rec.records if r["src"] == "driver"}
    assert all(r["status"] == "ok" for r in o.values())
    gap = {p: o[op]["t_req"] - at[key] for p, (op, key, _) in storehang.ROWS["storehang2"]["probes"].items()}
    assert gap["R1"] == 0 and 39.9 <= gap["P40"] <= 40.5
    assert at["o2"] - o["o1"]["t_ack"] >= 10  # both made and warm before R_R1; P40 running at it
    assert o["o2"]["t_ack"] < o["o3"]["t_req"] < at["o3"]  # R1 ended before P40 is paused and before R_P40
    assert o["o3"]["t_ack"] < at["o3"] < o["o4"]["t_req"]  # P40 paused before R_P40, hibernated after it


def _yaml_predicted(spec):
    """A report spec's prediction in the words of its exploratory.yaml `predicted` entry."""
    out = {}
    for kind, *a in spec["predicted"]:
        if kind == "fisher":
            out[f"fisher_{a[0]}_over_{a[1]}_p_below"] = a[2]
        else:
            out[f"{a[0]}_timeouts_at_{'least' if kind == 'min' else 'most'}"] = a[1]
    return out


@pytest.mark.parametrize("row,words", [
    ("storehang", ("E's hibernate times out in at least 13 of the valid trials, L's in at most 1",
                   "Pz's capture times out in at least 13 of the valid trials")),
    ("storehang2", ("P40's hibernate times out in at least 13 of the valid trials, R1's in at most 5",
                    "P40 against R1 gives p < 0.05.**"))])
def test_the_storehang_rows_are_exploratory_rows_run_with_their_faults_and_committed_predictions(row, words):
    import yaml
    from report import storehang
    x = {r["row"]: r for r in yaml.safe_load(open(os.path.join(PREREG, "exploratory.yaml"), encoding="utf-8"))["rows"]}
    w = x[row]
    assert (w["kind"], w["arm"], w["release"], w["n_per_arm"], w["clause"], w["P"], w["F"]) == \
           ("probe", "CAL", "0.1.29", 30, None, None, None)
    assert w["prediction"] == f"docs/{row}.md" and w["where"] == "single_node"
    assert w["predicted"] == _yaml_predicted(storehang.ROWS[row])
    doc = open(os.path.join(os.path.dirname(PREREG), "docs", f"{row}.md"), encoding="utf-8").read()
    assert all(t in doc for t in words)


@pytest.mark.parametrize("seed", SEEDS)
def test_1935_captures_66_times_removing_the_point_before_each(seed):
    from driver.workloads import r1935
    ops = generate(seed, "1935")["ops"]
    caps = [o for o in ops if o["op"] == "capture"]
    rms = [o for o in ops if o["op"] == "remove"]
    assert ops[0]["op"] == "create" and len(caps) == r1935.N_CAPTURES == 66 and len(rms) == 65
    assert [r["point"] for r in rms] == [c["point"] for c in caps[:-1]]  # each removes the one before the newest


@pytest.mark.parametrize("seed", SEEDS)
def test_2847_is_one_create_whose_probe_disk_is_grown_while_it_is_made(seed):
    from driver.driver import PROBE_DISK_BYTES
    s = generate(seed, "2847")
    (o,) = s["ops"]
    grow = o["args"]["probe_grow_early"]
    assert o["op"] == "create" and s["faults"] == [] and "disk_bytes" not in o["args"]
    assert grow in {(2 << 30) + k * r2847.MiB for k in (0, 256, 512)} and grow > PROBE_DISK_BYTES
    assert generate(seed, "2847")["schedule_hash"] == s["schedule_hash"]


@pytest.mark.parametrize("seed", SEEDS)
def test_2088_starts_from_the_later_of_two_points_over_the_earlier_points_probe_disk_then_over_its_own(seed):
    s = generate(seed, "2088")
    ops = s["ops"]
    assert [o["op"] for o in ops] == ["create", "capture", "capture", "start_from_point", "start_from_point"]
    early, late = ops[1]["point"], ops[2]["point"]
    assert early != late and ops[1]["machine"] == ops[2]["machine"] == "m0" and s["faults"] == []
    assert r2088.GAP_S[0] <= ops[2]["args"]["after_s"] <= r2088.GAP_S[1]
    wrong, control = ops[3], ops[4]
    assert wrong["point"] == control["point"] == late and wrong["args"]["probe_disk_from"] == early
    assert "probe_disk_from" not in control["args"] and wrong["machine"] != control["machine"]
    assert generate(seed, "2088")["schedule_hash"] == s["schedule_hash"]


@pytest.mark.parametrize("seed", SEEDS)
def test_2027_a_machine_with_most_is_grown_filled_and_shrunk_once_with_its_record_read_after_B(seed):
    import yaml
    create, grow, shrink = generate(seed, "2027")["ops"]
    assert create["op"] == "create" and create["args"]["most_memory"] == r2027.MOST == 2 << 30
    assert (create["args"]["cpus"], create["args"]["memory"]) == (1, r2027.MEMORY)
    assert grow["op"] == "resize" and grow["args"]["memory"] == r2027.MOST and "read_after_s" not in grow["args"]
    assert shrink["op"] == "resize" and shrink["args"]["memory"] == r2027.MEMORY
    assert shrink["args"]["exec_before"] == r2027.HELD and "remount" in r2027.HELD[0]
    assert sum(int(c.split("count=")[1].split()[0]) for c in r2027.HELD[1:]) == r2027.HELD_MIB
    B = yaml.safe_load(open(os.path.join(PREREG, "prereg.yaml"), encoding="utf-8"))["B"]
    assert shrink["args"]["read_after_s"] > B  # I6g judges only a read at least B after the answer


@pytest.mark.parametrize("seed", SEEDS)
def test_2847b_grows_the_probe_disk_past_what_the_image_makes(seed):
    """#2847 asked less than the trial image's 10 GiB, so it tested a shrink; #2847b asks more, as the issue does."""
    s = generate(seed, "2847b")
    (o,) = s["ops"]
    grow = o["args"]["probe_grow_early"]
    assert o["op"] == "create" and s["faults"] == []
    assert grow in {(12 << 30) + k * r2847.MiB for k in (0, 256, 512)} and grow > r2847b.IMAGE_MADE
