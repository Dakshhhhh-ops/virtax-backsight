"""I6a liveness: the window closes epsilon_ev after the op's own ack, a no-op op is settled by its ack, and a stop
that is not forced has its grace on top of B (checker/i6_settle.py, checker/_history.py)."""
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import checker  # noqa: E402

P = yaml.safe_load(open(os.path.join(ROOT, "prereg", "prereg.yaml"), encoding="utf-8"))
B, EPS = P["B"], P["epsilon_ev"]


class H:
    def __init__(self):
        self.recs = []

    def add(self, src, rt, **kw):
        r = {"src": src, "rt": rt, "id": f"r{len(self.recs)}", **kw}
        self.recs.append(r)
        return r

    def op(self, op, m, t0, t1, status="ok", **args):
        return self.add("driver", t1, op=op, op_id=f"{op}{t0}", args=args, t_req=t0, t_ack=t1, status=status,
                        machine=m, point=None)

    def ev(self, rt, m, state):
        return self.add("event", rt, at=rt, event_id=f"machine_phase:{m}:{state}:{rt}", kind="machine_phase",
                        machine=m, state=state, raw={})

    def i6a(self):
        return [v for v in checker.check(self.recs, {}, P) if v["clause"] == "I6a"]


def test_forced_stop_of_a_stopped_machine_is_settled_by_its_ack():
    """#2726's F arm: the cleanup's forced stop of an already stopped machine gets no phase event (virtax sends one
    only when the phase changes), and must not count as a hang."""
    h = H()
    h.op("create", "M", 0, 2, lineage="L0"); h.ev(1.9, "M", "running")
    h.op("stop", "M", 10, 11, force=True); h.ev(10.9, "M", "stopped")
    h.add("harness", 20, kind="settled")
    h.op("stop", "M", 25, 25.01, force=True)
    h.op("remove", "M", 25.02, 25.5); h.ev(25.4, "M", "removed")
    assert h.i6a() == []


def test_a_stop_of_a_running_machine_still_needs_its_event():
    h = H()
    h.op("create", "M", 0, 2, lineage="L0"); h.ev(1.9, "M", "running")
    h.op("stop", "M", 10, 11, force=True)  # acked, but the stream never says stopped
    assert [v["detail"] for v in h.i6a()] == ["stop on M reached no terminal event in its window"]


def test_event_after_the_next_request_but_within_epsilon_of_the_ack_is_the_ops():
    h = H()
    h.op("create", "M", 0, 2, lineage="L0")
    h.op("pause", "M", 2.003, 2.5)
    h.ev(2.004, "M", "running"); h.ev(2.49, "M", "paused")
    assert h.i6a() == []


def test_event_later_than_epsilon_after_the_ack_is_a_violation():
    h = H()
    h.op("create", "M", 0, 2, lineage="L0")
    h.ev(2 + EPS + 0.001, "M", "running")
    assert len(h.i6a()) == 1


def test_a_stop_that_is_not_forced_has_its_grace_on_top_of_B():
    h = H()
    h.op("create", "M", 0, 1, lineage="L0"); h.ev(0.9, "M", "running")
    h.op("stop", "M", 2, 2 + B + 9); h.ev(2 + B + 8.9, "M", "stopped")  # default grace 10 s
    assert h.i6a() == []
    h = H()
    h.op("create", "M", 0, 1, lineage="L0"); h.ev(0.9, "M", "running")
    h.op("stop", "M", 2, 2 + B + 1, force=True); h.ev(2 + B + 0.9, "M", "stopped")
    assert [v["detail"] for v in h.i6a()] == [f"stop not acked within its bound ({B:g} s)"]


def test_unwaited_long_grace_stop_is_settled_by_the_forced_stop_that_overtakes_it():
    """#3140's schedule: stop with a 300 s grace, not waited for, then a forced stop a few seconds later."""
    h = H()
    h.op("create", "M", 0, 1, lineage="L0"); h.ev(0.9, "M", "running")
    h.op("stop", "M", 3, 3.01, grace_s=300, wait=False)
    h.op("stop", "M", 10, 10.5, force=True); h.ev(10.4, "M", "stopped")
    assert h.i6a() == []
    h = H()  # not overtaken and never stopped, within its bound of B + 300 s: a hang
    h.op("create", "M", 0, 1, lineage="L0"); h.ev(0.9, "M", "running")
    h.op("stop", "M", 3, 3.01, grace_s=300, wait=False)
    assert len(h.i6a()) == 1


def test_a_missing_change_is_not_covered_by_the_next_ops_event():
    """create's running event never comes; the running event of a resume asked later must not stand in for it."""
    h = H()
    h.op("create", "M", 0, 0.5, lineage="L0")
    h.op("pause", "M", 0.6, 0.7); h.ev(0.65, "M", "paused")
    h.op("resume", "M", 0.8, 0.9); h.ev(0.85, "M", "running")
    assert [v["detail"] for v in h.i6a()] == ["create on M reached no terminal event in its window"]
