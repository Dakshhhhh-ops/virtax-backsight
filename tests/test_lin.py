"""Linearizability of the control plane (checker/lin.py): hand-made histories, the reference model, the mutants."""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from checker import check, lin  # noqa: E402
from mutants import EQUIVALENT, KILLING  # noqa: E402
from reference_model import full_history, load_params  # noqa: E402
from store.history import exploratory_params  # noqa: E402

P = {**load_params(), **exploratory_params()}  # mutators read tau_frozen too


class H:
    def __init__(self):
        self.recs = []

    def add(self, src, rt, **kw):
        r = {"src": src, "rt": rt, "id": f"r{len(self.recs)}", **kw}
        self.recs.append(r)
        return r

    def op(self, op, m, t0, t1, status="ok", point=None, **args):
        return self.add("driver", t1, op=op, op_id=f"o{len(self.recs)}", args=args, t_req=t0, t_ack=t1,
                        status=status, machine=m, point=point)

    def ev(self, rt, m, state):
        return self.add("event", rt, at=rt, event_id=f"machine_phase:{m}:{state}:{rt}", kind="machine_phase",
                        machine=m, state=state, raw={})

    def lin(self, **kw):
        return lin.analyse(self.recs, {}, P, **kw)


def made(h, m="M"):
    h.op("create", m, 0, 1)
    h.ev(0.9, m, "running")


def test_concurrent_ops_have_a_witness():
    """pause and hibernate overlap: only pause-then-hibernate is legal, and the witness says so."""
    h = H()
    made(h)
    p = h.op("pause", "M", 2, 5)
    hb = h.op("hibernate", "M", 3, 4)
    e1, e2 = h.ev(3.5, "M", "paused"), h.ev(5.5, "M", "hibernated")
    r = h.lin()
    assert r["verdict"] == "linearizable"
    w = r["components"][0]["witness"]
    ids = [x.split(":")[0] for x in w]
    assert ids.index(p["id"]) < ids.index(e1["id"]) < ids.index(hb["id"]) < ids.index(e2["id"])


def test_real_time_order_is_kept():
    """The same two ops one after the other: hibernate then pause is illegal, and pause cannot move first."""
    h = H()
    made(h)
    hb = h.op("hibernate", "M", 2, 3)
    p = h.op("pause", "M", 4, 5)
    r = h.lin()
    assert r["verdict"] == "not linearizable"
    assert r["components"][0]["window"]["records"] == [hb["id"], p["id"]]  # create is not needed to see it


def test_an_event_no_order_explains():
    h = H()
    made(h)
    h.op("pause", "M", 2, 3)
    e = h.ev(2.5, "M", "hibernated")
    r = h.lin()
    assert r["verdict"] == "not linearizable"
    win = r["components"][0]["window"]
    assert e["id"] in win["records"] and len(win["records"]) == 2
    assert any("hibernated" in d for d in win["detail"])


def test_a_late_event_is_not_a_violation():
    """An event may reach the recorder long after the change it reports, even after later ops were answered."""
    h = H()
    made(h)
    h.op("pause", "M", 2, 3)
    h.op("resume", "M", 4, 5)
    h.ev(5.5, "M", "paused")
    h.ev(5.6, "M", "running")
    assert h.lin()["verdict"] == "linearizable"


def test_events_in_virtax_order_cannot_go_back():
    """One machine's events were sent in `at` order: paused, running, paused needs a second pause. Without the first
    event, the running one may be the create's, sent before the pause."""
    h = H()
    made(h)
    h.op("pause", "M", 2, 3)
    h.op("resume", "M", 4, 5)
    first = h.ev(3.5, "M", "paused")
    h.ev(5.5, "M", "running")
    h.ev(6.0, "M", "paused")
    assert h.lin()["verdict"] == "not linearizable"
    h.recs.remove(first)
    assert h.lin()["verdict"] == "linearizable"


def test_a_timeout_may_take_effect_or_not():
    took = H()
    made(took)
    t = took.op("pause", "M", 2, 32, status="error:timeout")
    took.ev(35, "M", "paused")  # after the driver gave up: virtax still acted
    took.op("resume", "M", 40, 41)
    r = took.lin()
    assert r["verdict"] == "linearizable"
    assert t["id"] + ":took effect" in r["components"][0]["witness"]

    never = H()
    made(never)
    t = never.op("pause", "M", 2, 32, status="error:timeout")
    never.op("stop", "M", 40, 41, force=True)
    never.ev(40.5, "M", "stopped")
    r = never.lin()
    assert r["verdict"] == "linearizable"
    assert not any(x.startswith(t["id"]) for x in r["components"][0]["witness"])

    # an ok resume after it needs the pause to have happened, and no event contradicts it
    h = H()
    made(h)
    h.op("pause", "M", 2, 32, status="error:timeout")
    h.op("resume", "M", 40, 41)
    assert h.lin()["verdict"] == "linearizable"


def test_an_op_not_waited_for_takes_effect_after_its_ack():
    h = H()
    made(h)
    h.op("stop", "M", 2, 2.01, wait=False)
    h.ev(12, "M", "stopped")  # the grace ran out ten seconds later
    h.op("remove", "M", 13, 14)
    h.ev(13.5, "M", "removed")
    assert h.lin()["verdict"] == "linearizable"


def test_a_fault_may_stop_its_machine():
    h = H()
    made(h)
    h.ev(5, "M", "stopped")
    assert h.lin()["verdict"] == "not linearizable"
    h.add("nemesis", 4, fault="kill", target="vmm", t_send=4, pid_map={"10": ["M"]}, trigger="t")
    assert h.lin()["verdict"] == "linearizable"


def test_points_join_machines_into_one_group():
    h = H()
    made(h, "A")
    h.op("capture", "A", 2, 3, point="P")
    h.op("start_from_point", "B", 4, 5, point="P")
    h.ev(4.9, "B", "running")
    made(h, "C")  # no op joins C to A, B or P
    r = h.lin()
    assert r["verdict"] == "linearizable"
    assert sorted(c["machines"] for c in r["components"]) == [["A", "B"], ["C"]]
    h.op("remove", None, 6, 7, point="P")
    h.op("start_from_point", "D", 8, 9, point="P")  # from a point already removed
    assert h.lin()["verdict"] == "not linearizable"


def test_an_op_that_changes_nothing_now_may_still_go_later():
    """A forced stop of a stopped machine overlaps a start: only start-then-stop explains the last event."""
    h = H()
    made(h)
    h.op("stop", "M", 1.5, 2, force=True)
    h.ev(1.9, "M", "stopped")
    h.op("stop", "M", 3, 10, force=True)
    h.op("start", "M", 4, 5)
    h.ev(4.9, "M", "running")
    h.ev(10.5, "M", "stopped")
    assert h.lin()["verdict"] == "linearizable"


def test_a_fork_needs_its_parent_running_or_paused():
    h = H()
    made(h, "A")
    h.op("hibernate", "A", 2, 3)
    h.op("fork", "B", 4, 5, point="P", parent="A")
    assert h.lin()["verdict"] == "not linearizable"
    h.op("wake", "A", 3.5, 4.5)  # overlapping the fork: the wake may come first
    assert h.lin()["verdict"] == "linearizable"


def test_budget_exhaustion_is_undecided():
    h = H()
    made(h)
    h.op("pause", "M", 2, 5)
    h.op("hibernate", "M", 3, 4)
    assert h.lin(budget=1)["verdict"] == "undecided"
    assert h.lin()["verdict"] == "linearizable"


def test_reference_model_is_linearizable():
    for seed in range(8):
        hist, env = full_history(seed, P)
        r = lin.analyse(hist, env, P)
        assert r["verdict"] == "linearizable", (seed, r)


def test_only_a_phase_no_op_caused_breaks_linearizability():
    """Of the mutants, only M12 (a `stopped` event for a machine before any op made it) changes what the control
    plane reports. The rest change guest records (M8 a heartbeat, I4a) or remove observations (M11's lost terminal
    events: an observation missing constrains nothing), and M19 marks a move failed: an error status says nothing
    certain about whether virtax acted, so the move may still have happened. No equivalent mutant is flagged."""
    broken = {}
    for seed in range(20):
        hist, env = full_history(seed, P)
        rng = random.Random(seed * 7919 + 1)
        for name, fn in [(n, f) for n, (f, _) in KILLING.items()] + list(EQUIVALENT.items()):
            m = fn(hist, env, P, rng)
            if m is None:
                continue
            v = lin.analyse(m[0], m[1], P)["verdict"]
            assert v != "undecided", (name, seed)
            broken.setdefault(name, set()).add(v)
    assert {n for n, vs in broken.items() if "not linearizable" in vs} == {"M12"}
    assert broken["M12"] == {"not linearizable"}


def test_lin_is_not_a_stage1_clause():
    import checker

    assert all(c.__module__ != "checker.lin" for c in checker.CLAUSES)
    hist, env = full_history(0, P)
    assert check(hist, env, P) == []
