"""checker/reach.py: every precondition predicate on a hand-built history where it holds and one where it does not."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from checker import reach  # noqa: E402
from checker._history import Index  # noqa: E402
from test_checker_unit import H, P  # noqa: E402


def count(fn, h, env=None):
    return fn(Index(h.recs, env or {}, {**P, "tau_frozen": 5.0}))


def h1987(held):
    h = H()
    t = 1.0
    for i in range(held):
        h.op("capture", "m1", t, t + 0.01, point=f"p{i}")
        t += 0.1
    h.op("capture", "m1", t, t + 0.01, point="pk", args={"wait": False})
    h.op("start_from_point", "m2", t + 5, t + 6, point="pk", args={"lineage": "L2"})
    h.pr("disk_read", t + 7, m="m2", L="L2", prefix_end=3, m_s=5, valid=True)
    return h


def test_1987_a_readback_of_a_copy_of_the_64th_layer():
    env = {"lineage_parent": {"L2": "L"}}
    assert count(reach.r1987, h1987(63), env) == 1
    assert count(reach.r1987, h1987(10), env) == 0


def h2058(plug_at):
    h = H()
    h.op("capture", "m1", 1.0, 1.01, point="p1", args={"wait": False})
    h.add("event", 2.0, at=1, event_id="point_ready:p1", kind="point_ready", machine="m1", state=None,
          raw={"point": "p1"})
    h.op("plug", "m1", plug_at, plug_at + 0.01)
    h.op("start_from_point", "m2", 3.0, 3.5, point="p1", args={"lineage": "L2"})
    return h


def test_2058_a_plug_while_a_capture_still_waits():
    assert count(reach.r2058, h2058(1.5)) == 1
    assert count(reach.r2058, h2058(2.5)) == 0  # the point was ready before the plug


def test_2051_unplug_then_hibernate_then_wake():
    h = H()
    for op, t in (("unplug", 1), ("hibernate", 2), ("wake", 3)):
        h.op(op, "m1", t, t + 0.1)
    assert count(reach.r2051, h) == 1
    g = H()
    for op, t in (("unplug", 1), ("pause", 1.5), ("hibernate", 2), ("wake", 3)):
        g.op(op, "m1", t, t + 0.1)
    assert count(reach.r2051, g) == 0


def h2980(machines):
    h = H()
    for i, m in enumerate(machines):
        h.op("start_from_point", m, 1.0, 1.1, point="p1", args={"lineage": f"L{i}"})
        h.pr("entropy_draw", 1.2, m=m, L=f"L{i}", boot="b", seq=10 + i, mono=100 + i, sample=f"s{i}")
    return h


def test_2980_pairs_of_copies_of_one_point_with_a_draw():
    assert count(reach.r2980, h2980(["m2", "m3", "m4"])) == 3
    assert count(reach.r2980, h2980(["m2"])) == 0


def h2447(op):
    h = H()
    h.pr("clock", 1.04, seq=1, mono=1_000_000_000, real=0)
    h.op(op, "m1", 1.05, 1.06)
    h.op("resume" if op == "pause" else "wake", "m1", 3.0, 3.01)
    h.pr("clock", 3.05, seq=2, mono=1_030_000_000, real=0)
    return h


def test_2447_a_judged_pair_across_a_pause():
    assert count(reach.r2447, h2447("pause")) == 1
    assert count(reach.r2447, h2447("hibernate")) == 0


def h_until(op, met, status="ok"):
    h = H()
    h.op(op, "m1", 1.0, 31.0, status=status, args={"force": True, "until_met": met})
    return h


def test_2726_a_forced_stop_asked_while_the_disk_waits():
    assert count(reach.r2726, h_until("stop", True, "error:timeout")) == 1
    assert count(reach.r2726, h_until("stop", False)) == 0


def test_3052_a_capture_asked_while_the_disk_waits():
    assert count(reach.r3052, h_until("capture", True)) == 1
    assert count(reach.r3052, h_until("capture", False)) == 0


def h_storage(kind, fault, t_send):
    h = H()
    if kind == "grow":
        h.op("grow", "m1", 10.0, 10.5, args={"disk_bytes": 1 << 30})
    else:
        h.op("capture", "m1", 10.0, 10.5, point="p1")
    h.add("nemesis", t_send, fault=fault, target="virtax-storage", t_send=t_send, pid_map={})
    return h


def test_2821_a_grow_while_storage_is_down():
    assert count(reach.r2821, h_storage("grow", "kill", 10.01)) == 1
    assert count(reach.r2821, h_storage("grow", "kill", 9.0)) == 1  # killed 1 s before: still down
    assert count(reach.r2821, h_storage("grow", "kill", 5.0)) == 0  # back up before the grow


def test_2017_a_storage_restart_between_capture_and_ready():
    assert count(reach.r2017, h_storage("capture", "restart", 10.2)) == 1
    assert count(reach.r2017, h_storage("capture", "restart", 10.6)) == 0


def h2979(replied):
    h = H()
    h.op("create", "m1", 1.0, 2.0, args={"addr": "10.64.0.2", "echo": True})
    h.pr("echo_req", 2.5, m="m1", token="t1")
    if replied:
        h.pr("echo", 2.6, m="m1", token="t1")
    h.op("remove", "m1", 5.0, 5.1)
    h.op("create", "m2", 6.0, 7.0, args={"addr": "10.64.0.2", "address_of": "m1", "echo": True})
    h.pr("heartbeat", 7.5, m="m2")
    return h


def test_2979_flow_then_address_reuse_then_a_listener():
    assert count(reach.r2979, h2979(True)) == 1
    assert count(reach.r2979, h2979(False)) == 0
    assert count(reach.r2979_stages, h2979(False)) == (0, 1, 1, 0)


def h3073(second_at):
    h = H()
    h.op("start_from_point", "m2", 1.0, 1.5, point="p1", args={"lineage": "L2"})
    h.op("start_from_point", "m3", second_at, second_at + 0.4, point="p1", args={"lineage": "L3"})
    h.pr("heartbeat", 3.0, m="m2", w="w0")
    h.pr("heartbeat", 3.0, m="m3", w="w0")
    return h


def test_3073_overlapping_starts_on_one_worker():
    assert count(reach.r3073, h3073(1.2)) == 1
    assert count(reach.r3073, h3073(2.0)) == 0


def h3140(stopped_at):
    h = H()
    h.op("stop", "m1", 1.0, 1.01, args={"wait": False, "grace_s": 300})
    h.op("create", "m2", 2.0, 2.5)
    h.pr("heartbeat", 3.0, m="m1", w="w0")
    h.pr("heartbeat", 3.0, m="m2", w="w0")
    h.ev("m1", "stopped", stopped_at)
    return h


def test_3140_a_machine_placed_beside_one_still_stopping():
    assert count(reach.r3140, h3140(5.0)) == 1
    assert count(reach.r3140, h3140(2.2)) == 0  # stopped before the second machine arrived


def h246(capture_at):
    h = H()
    h.op("hibernate", "m1", 1.0, 2.0)
    h.op("capture", "m1", capture_at, capture_at + 0.1, point="p1")
    h.op("wake", "m1", 10.0, 10.5)
    return h


def test_246_a_capture_of_a_hibernated_machine():
    assert count(reach.r246, h246(5.0)) == 1
    assert count(reach.r246, h246(1.5)) == 0  # asked before the hibernation settled


def h2869(guest_mem):
    h = H()
    h.op("resize", "m1", 1.0, 2.0, args={"memory": 256, "read_memory": 256, "t_read": 37.0})
    h.pr("size", 38.0, mem_bytes=guest_mem, disk_bytes=0)
    return h


def test_2869_a_settled_shrink_the_guest_could_not_give_back():
    assert count(reach.r2869, h2869(1000)) == 1
    assert count(reach.r2869, h2869(200)) == 0


def test_settled_clock_sample():
    h = H()
    h.settled(10.0)
    h.pr("clock", 11.0, mono=1, real=11 * 10**9)
    assert count(reach.settled_clock, h) == 1
    g = H()
    g.pr("clock", 9.0, mono=1, real=9 * 10**9)
    g.settled(10.0)
    assert count(reach.settled_clock, g) == 0


@pytest.mark.parametrize("op,total,grown", [("create", 1, 0), ("grow", 1, 1)])
def test_settled_size_and_after_a_grow(op, total, grown):
    h = H()
    h.op(op, "m1", 0.0, 0.5, args={"disk_bytes": 100})
    h.settled(10.0)
    h.pr("size", 11.0, disk_bytes=100, mem_bytes=0)
    assert count(reach.settled_size, h) == total
    assert count(reach.settled_grown_size, h) == grown
    g = H()
    g.settled(10.0)
    g.pr("size", 11.0, disk_bytes=100, mem_bytes=0)  # no API size to compare
    assert count(reach.settled_size, g) == 0


def test_settled_heartbeat_after_a_leave_state():
    h = H()
    h.ev("m1", "stopped", 5.0)
    h.settled(10.0)
    h.pr("heartbeat", 11.0)
    assert count(reach.settled_beat, h) == 1
    g = H()
    g.ev("m1", "running", 5.0)
    g.settled(10.0)
    g.pr("heartbeat", 11.0)
    assert count(reach.settled_beat, g) == 0


def test_2099_a_hibernate_right_after_a_plug_made_while_paused():
    h = H()
    for op, t in (("pause", 1), ("plug", 2), ("hibernate", 3), ("wake", 4)):
        h.op(op, "m1", t, t + 0.1)
    assert count(reach.r2099, h) == 1
    g = H()
    for op, t in (("pause", 1), ("resume", 1.5), ("plug", 2), ("hibernate", 3)):
        g.op(op, "m1", t, t + 0.1)
    assert count(reach.r2099, g) == 0  # resumed before the plug


def test_1992_is_2726s_precondition():
    assert reach.ROWS["#1992"] == ("I6a", reach.r1992)
    h = H()
    h.op("stop", "m1", 1, 2, args={"force": True, "until_met": True})
    assert count(reach.r1992, h) == count(reach.r2726, h) == 1


def test_2398_counts_captures_63_generations_down_a_line():
    def h(n):
        g = H()
        t = 1.0
        for i in range(n):
            g.op("capture", f"m{i}", t, t + 0.01, point=f"p{i}")
            g.op("start_from_point", f"m{i + 1}", t + 0.02, t + 0.03, point=f"p{i}")
            t += 0.1
        g.op("capture", f"m{n}", t, t + 30, point=None, status="error:timeout")
        return g
    assert count(reach.r2398, h(63)) == 1  # m63's capture, the line's 64th, though it hung
    assert count(reach.r2398, h(62)) == 0
    g = H()
    for i in range(70):  # one machine captured 70 times is #1935's situation, not a line
        g.op("capture", "m0", 1 + i / 10, 1.01 + i / 10, point=f"p{i}")
    assert count(reach.r2398, g) == 0


def test_1935_the_64th_capture_with_only_the_newest_point_kept():
    def h(n, keep_all=False):
        g = H()
        t = 1.0
        for i in range(n):
            g.op("capture", "m1", t, t + 0.01, point=f"p{i}")
            if i and not keep_all:
                g.op("remove", None, t + 0.02, t + 0.03, point=f"p{i - 1}")
            t += 0.1
        return g
    assert count(reach.r1935, h(66)) == 3  # the 64th, 65th and 66th
    assert count(reach.r1935, h(63)) == 0
    assert count(reach.r1935, h(66, keep_all=True)) == 0  # every point kept: #1987's situation, not #1935's


def test_2847_a_grow_answered_ok_while_the_probe_disk_was_still_made():
    def h(status="ok", answer_ready=False, grown=True):
        g = H()
        pg = {"asked_ready": False, "status": status, "answered": 2 << 30 if status == "ok" else None,
              "answer_ready": answer_ready if status == "ok" else None, "made_size": 1 << 30}
        g.op("create", "m1", 1.0, 5.0, args={"disk_bytes": 1 << 30, **({"probe_grow": pg} if grown else {})})
        return g
    assert reach.ROWS["#2847"] == ("I6b", reach.r2847)
    assert count(reach.r2847, h()) == 1
    assert count(reach.r2847, h(answer_ready=True)) == 0  # the grow came after the disk was made: kept on both arms
    assert count(reach.r2847, h(status="error:VirtaxError.NotReady")) == 0  # F: refused
    assert count(reach.r2847, h(grown=False)) == 0


def test_2088_a_readback_of_a_copy_started_over_an_earlier_points_probe_disk():
    def h(status="ok", early="p0", late_t=10.0, m_s=5):
        g = H()
        g.op("capture", "m1", 1.0, 1.01, point="p0")
        g.op("capture", "m1", late_t, late_t + 0.01, point="p1")
        g.op("start_from_point", "m2", 12.0, 12.5, point="p1", status=status,
             args={"lineage": "L2", **({"probe_disk_from": early} if early else {})})
        g.pr("disk_read", 13.0, m="m2", L="L2", prefix_end=3, m_s=m_s, valid=True)
        return g
    assert reach.ROWS["#2088"] == ("I3c", reach.r2088)
    assert count(reach.r2088, h()) == 1
    assert count(reach.r2088, h(status="error:VirtaxError")) == 0  # F: refused, no copy ran
    assert count(reach.r2088, h(early=None)) == 0  # the control start, over the point's own disks
    assert count(reach.r2088, h(late_t=0.5)) == 0  # the disk's point is not the earlier one
    assert count(reach.r2088, h(m_s=0)) == 0  # a readback that carried no memory is not the one I3c judges


def test_2027_a_settled_shrink_of_a_machine_made_with_most():
    def h(most=True, guest_mem=1000):
        g = H()
        g.op("create", "m1", 0.0, 0.5, args={"lineage": "L", **({"most_memory": 2048} if most else {})})
        g.op("resize", "m1", 1.0, 2.0, args={"memory": 256, "read_memory": 256, "t_read": 37.0})
        g.pr("size", 38.0, mem_bytes=guest_mem, disk_bytes=0)
        return g
    assert reach.ROWS["#2027"] == ("I6g", reach.r2027)
    assert count(reach.r2027, h()) == 1
    assert count(reach.r2027, h(guest_mem=200)) == 0  # the guest gave it back
    assert count(reach.r2027, h(most=False)) == 0  # no `most`: #2869's situation
    assert count(reach.r2869, h()) == count(reach.r2869, h(most=False)) == 1  # r2869 counts either, as before
