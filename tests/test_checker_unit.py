"""Hand-built histories: per clause, one passing and at least two failing."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checker import check  # noqa: E402
from checker._history import Index  # noqa: E402
from checker import i1_clocks as c1, i2_memory as c2, i3_disk as c3  # noqa: E402
from checker import i4_one_running as c4, i5_entropy as c5, i6_settle as c6  # noqa: E402

P = {"epsilon_rt": 0.05, "epsilon_t": 0.005, "pi": 0.02, "k_inflight": 3, "B": 30.0, "epsilon_ev": 2.0,
     "delta_pool": 1000, "M": 256}
NS = 10**9


class H:
    """Tiny history builder."""

    def __init__(self):
        self.recs, self.n = [], 0

    def add(self, src, rt, **kw):
        self.n += 1
        r = {"src": src, "rt": rt, "id": f"x{self.n}", **kw}
        self.recs.append(r)
        return r

    def op(self, op, m, t_req, t_ack, status="ok", args=None, point=None):
        return self.add("driver", t_ack, op=op, op_id=f"o{self.n}", args=args or {}, t_req=t_req, t_ack=t_ack,
                        status=status, machine=m, point=point)

    def ev(self, m, state, rt, at=None, eid=None):
        return self.add("event", rt, at=rt if at is None else at, event_id=eid or f"e{self.n}", kind="machine",
                        machine=m, state=state, raw={})

    def pr(self, kind, rt, m="m1", L="L", w="w0", seq=None, **kw):
        return self.add("probe", rt, machine=m, worker=w, lineage=L, seq=self.n if seq is None else seq,
                        kind=kind, **kw)

    def settled(self, rt):
        return self.add("harness", rt, kind="settled")


def run(fn, h, env=None):
    return fn(Index(h.recs, env or {}, P))


def flags(h, env=None):
    v = check(h.recs, env or {}, P)
    ids = {r["id"] for r in h.recs}
    assert all(set(x["record_ids"]) <= ids for x in v)
    return {x["clause"] for x in v}


def fails(fn, clause, h, env=None):
    assert run(fn, h, env), f"{clause} not flagged"
    assert clause in flags(h, env)


# ---------------------------------------------------------------- I1
def clock(h, rt, mono, seq=None, real=None, **kw):
    return h.pr("clock", rt, seq=seq, mono=mono, mono_raw=mono, real=int((rt if real is None else real) * NS),
                tsc=mono, **kw)


def test_i1a():
    h = H(); clock(h, 1.0, 100); clock(h, 1.02, 200)
    assert run(c1.i1a, h) == []
    h = H(); clock(h, 1.0, 100); clock(h, 1.02, 99)  # back by 1 ns
    fails(c1.i1a, "I1a", h)
    h = H(); clock(h, 1.0, 500, seq=2); clock(h, 0.99, 600, seq=1)  # ordered by seq, not receipt
    fails(c1.i1a, "I1a", h)


def test_i1b():
    h = H(); h.settled(0.5); clock(h, 1.0, 1, real=1.04); clock(h, 1.1, 2, real=1.13, rtt=100_000_000)
    assert run(c1.i1b, h) == []
    h = H(); h.settled(0.5); clock(h, 1.0, 1, real=0.8)
    fails(c1.i1b, "I1b", h)
    h = H(); h.settled(0.5); clock(h, 1.0, 1, real=1.051)
    fails(c1.i1b, "I1b", h)
    h = H(); h.settled(0.5); h.op("pause", "m9", 0.9, 0.91); clock(h, 1.0, 1, real=0.2)
    assert run(c1.i1b, h) == []  # not settled: not judged


def test_i1c():
    pi, eps = int(P["pi"] * NS), int(P["epsilon_t"] * NS)
    h = H(); clock(h, 1.0, 0); h.op("pause", "m1", 1.05, 1.06); clock(h, 1.5, pi)
    assert run(c1.i1c, h) == []
    h = H(); clock(h, 1.0, 0); h.op("pause", "m1", 1.05, 1.06); clock(h, 1.5, int(0.5 * NS))
    fails(c1.i1c, "I1c", h)
    # the guest may also have run from the resume's request (1.4) to the next sample (1.5): 0.1 s more
    for extra, bad in ((-10**6, False), (10**6, True)):
        h = H(); clock(h, 1.0, 0); h.op("pause", "m1", 1.05, 1.06); h.op("resume", "m1", 1.4, 1.41)
        clock(h, 1.5, pi + eps + int(0.1 * NS) + extra)
        if bad:
            fails(c1.i1c, "I1c", h)
        else:
            assert run(c1.i1c, h) == []
    # a switch-over: from the move's request (1.0) the guest may run on the destination
    h = H(); clock(h, 1.0, 0); h.op("move", "m1", 1.0, 1.2)
    h.add("moving", 1.01, machine="m1", step="SWITCHING_OVER", raw={})
    clock(h, 1.03, pi + eps + int(0.03 * NS) + 10**6)
    fails(c1.i1c, "I1c", h)
    # the request is not a suspension instant: a guest still running after it is not judged there
    h = H(); clock(h, 1.0, 0); h.op("hibernate", "m1", 1.01, 3.0); clock(h, 1.02, pi + eps + 10**6)
    assert run(c1.i1c, h) == []


def test_i1d():
    h = H(); h.pr("timer", 1.0, t0=100, d=1000, t1=1100 + 10**6)
    assert run(c1.i1d, h) == []
    h = H(); h.pr("timer", 1.0, t0=100, d=1000, t1=1099)
    fails(c1.i1d, "I1d", h)
    h = H(); h.pr("timer", 1.0, t0=100, d=1000, t1=1100 + int(P["epsilon_t"] * NS) + 1)
    fails(c1.i1d, "I1d", h)


# ---------------------------------------------------------------- I2
ENV = {"lineage_parent": {"C": "L", "S": "L", "D": "C"}}


def test_i2a():
    h = H(); h.pr("canary_read", 1.0, L="D", pages=[[1, "L", 1], [2, "C", 2], [3, "D", 3], [4, None, 0]],
                  before_first_write=False)
    assert run(c2.i2a, h, ENV) == []
    h = H(); h.pr("canary_read", 1.0, L="C", pages=[[1, "S", 1]], before_first_write=False)  # sibling
    fails(c2.i2a, "I2a", h, ENV)
    h = H(); h.pr("canary_read", 1.0, L="C", pages=[[1, "X", 1]], before_first_write=False)  # unrelated
    fails(c2.i2a, "I2a", h, ENV)
    h = H(); h.pr("canary_read", 1.0, L="C", pages=[[1, None, 1]], before_first_write=False)  # untagged
    fails(c2.i2a, "I2a", h, ENV)


def snap(h, g_pages, g_reports):
    for rt, g in g_reports:
        h.pr("canary_g", rt, m="mp", L="L", g=g)
    h.op("fork", "mc", 1.0, 1.004, args={"lineage": "C", "parent": "mp"}, point="P1")
    h.pr("canary_read", 1.005, m="mc", L="C", pages=g_pages, before_first_write=True)


def test_i2b():
    good = [[44, "L", 300], [43, "L", 299], [45, "L", 45]]  # g* = 300 exactly
    h = H(); snap(h, good, [(0.9, 256), (1.1, 512)])
    assert run(c2.i2b, h, ENV) == []
    h = H(); snap(h, [[44, "L", 300], [43, "L", 43], [45, "L", 45]], [(0.9, 256), (1.1, 512)])  # torn: g*-256
    fails(c2.i2b, "I2b", h, ENV)
    h = H(); snap(h, good, [(0.9, 768), (1.1, 1024)])  # point older than what was reported before capture
    fails(c2.i2b, "I2b", h, ENV)
    h = H(); snap(h, [[88, "L", 600], [87, "L", 599], [89, "L", 345]], [(0.9, 0), (1.1, 256)])  # too new
    fails(c2.i2b, "I2b", h, ENV)


def moved(h, pages, g_before):
    h.pr("canary_g", 0.9, g=g_before)
    h.op("move", "m1", 1.0, 1.05)
    h.add("moving", 1.02, machine="m1", step="SWITCHING_OVER", raw={})
    h.add("moving", 1.04, machine="m1", step="DONE", raw={})
    h.pr("canary_read", 1.1, pages=pages, before_first_write=False)


def test_i2c():
    h = H(); moved(h, [[44, "L", 556], [43, "L", 555]], 512)
    assert run(c2.i2c, h) == []
    h = H(); moved(h, [[44, "L", 556], [43, "L", 299]], 512)  # lost last pre-copy write of page 43
    fails(c2.i2c, "I2c", h)
    h = H(); moved(h, [[44, "L", 300], [43, "L", 299], [45, "L", 45]], 512)  # whole region stale
    fails(c2.i2c, "I2c", h)


def test_i2d_is_covered_by_a_to_c():
    h = H(); h.pr("canary_read", 1.0, L="D", pages=[[1, "S", 1]], before_first_write=False)
    assert run(c2.i2d, h, ENV) == []
    assert "I2a" in flags(h, ENV)  # a depth-2 node's foreign tag is caught by I2a


# ---------------------------------------------------------------- I3
def dread(h, rt, L="L", m="m1", **kw):
    base = {"prefix_end": 5, "valid": True, "fresh_nonzero": [], "m_s": None}
    base.update(kw)
    return h.pr("disk_read", rt, m=m, L=L, **base)


def test_i3a():
    h = H(); h.pr("disk_flushed", 1.0, s=5); h.op("move", "m1", 1.1, 1.12); h.pr("disk_flushed", 1.15, s=6)
    dread(h, 1.2, prefix_end=5)  # s=6 was flushed after the op began: may be lost
    assert run(c3.i3a, h) == []
    h = H(); h.pr("disk_flushed", 1.0, s=5); h.op("move", "m1", 1.1, 1.12); dread(h, 1.2, prefix_end=4)
    fails(c3.i3a, "I3a", h)
    h = H(); h.pr("disk_flushed", 1.0, s=5); h.op("move", "m1", 1.1, 1.12); dread(h, 1.2, valid=False)
    fails(c3.i3a, "I3a", h)
    h = H(); h.pr("disk_flushed", 0.9, m="mp", s=7)
    h.op("fork", "mc", 1.0, 1.004, args={"lineage": "C", "parent": "mp"}, point="P1")
    dread(h, 1.01, L="C", m="mc", prefix_end=6)  # child lost a record its parent flushed before the capture
    fails(c3.i3a, "I3a", h, ENV)


def test_i3b():
    h = H(); dread(h, 1.0)
    assert run(c3.i3b, h) == []
    h = H(); dread(h, 1.0, fresh_nonzero=[3])
    fails(c3.i3b, "I3b", h)
    h = H(); dread(h, 1.0, fresh_nonzero=[0, 1])
    fails(c3.i3b, "I3b", h)


def test_i3c():
    h = H(); dread(h, 1.0, prefix_end=5, m_s=5)
    assert run(c3.i3c, h) == []
    h = H(); dread(h, 1.0, prefix_end=4, m_s=5)
    fails(c3.i3c, "I3c", h)
    h = H(); dread(h, 1.0, prefix_end=0, m_s=1)
    fails(c3.i3c, "I3c", h)


# ---------------------------------------------------------------- I4
def hb(h, rt, seq, w="w0", m="m1"):
    return h.pr("heartbeat", rt, m=m, w=w, seq=seq)


def test_i4a():
    h = H(); hb(h, 1.0, 1); hb(h, 1.02, 2); hb(h, 1.03, 2)  # same worker resend is fine
    assert run(c4.i4a, h) == []
    h = H(); hb(h, 1.0, 1); hb(h, 1.02, 2); hb(h, 1.021, 2, w="w1")
    fails(c4.i4a, "I4a", h)
    h = H(); hb(h, 1.0, 1); hb(h, 5.0, 1, w="w1")
    fails(c4.i4a, "I4a", h)


def move_so(h, so=1.02):
    h.op("move", "m1", 1.0, 1.05)
    h.add("moving", so, machine="m1", step="SWITCHING_OVER", raw={})


def test_i4b():
    h = H(); move_so(h); hb(h, 1.0, 1); hb(h, 1.01, 2); hb(h, 1.03, 3, w="w1")
    assert run(c4.i4b, h) == []
    h = H(); hb(h, 1.0, 1); hb(h, 1.02, 2, w="w1")  # no move at all
    fails(c4.i4b, "I4b", h)
    h = H(); move_so(h); hb(h, 1.0, 1); hb(h, 1.015, 2, w="w1")  # before SWITCHING_OVER
    fails(c4.i4b, "I4b", h)
    h = H(); move_so(h); hb(h, 1.0, 1); hb(h, 1.03, 2, w="w1"); hb(h, 1.04, 3)  # two switches, one move
    fails(c4.i4b, "I4b", h)


def stopped(h):
    h.op("stop", "m1", 1.0, 1.004)
    h.ev("m1", "stopped", 1.003)
    return 1.004


def test_i4c():
    h = H(); ts = stopped(h)
    for k in range(3):
        hb(h, ts + 0.01 * (k + 1), 10 + k)
    assert run(c4.i4c, h) == []
    h = H(); ts = stopped(h)
    for k in range(4):
        hb(h, ts + 0.005 * (k + 1), 10 + k)
    fails(c4.i4c, "I4c", h)
    h = H(); ts = stopped(h); hb(h, ts + 3 * P["pi"], 10)
    fails(c4.i4c, "I4c", h)


# ---------------------------------------------------------------- I5
def two_from(h, op, s1, s2):
    for m, s in (("m1", s1), ("m2", s2)):
        h.op(op, m, 1.0, 1.004, point="P1")
        h.pr("entropy", 1.005, m=m, sample=s)


def test_i5():
    h = H(); two_from(h, "start_from_point", "aa" * 32, "bb" * 32)
    assert run(c5.i5, h) == []
    h = H(); two_from(h, "start_from_point", "aa" * 32, "aa" * 32)
    fails(c5.i5, "I5", h)
    h = H(); two_from(h, "wake", "cc" * 32, "cc" * 32)
    fails(c5.i5, "I5", h)


# ---------------------------------------------------------------- I6
def test_i6a():
    h = H(); stopped(h); h.op("capture", "m1", 2.0, 2.01, point="P1")
    assert run(c6.i6a, h) == []
    h = H(); h.op("stop", "m1", 1.0, 1.004)  # no terminal event
    fails(c6.i6a, "I6a", h)
    h = H(); h.op("capture", "m1", 1.0, 1.0 + P["B"] + 1)
    fails(c6.i6a, "I6a", h)
    h = H(); h.op("stop", "m1", 1.0, 1.004); h.op("start", "m1", 2.0, 2.004); h.ev("m1", "running", 2.003)
    h.ev("m1", "stopped", 1.004 + P["epsilon_ev"] + 0.5)  # arrives later than epsilon_ev after the stop's ack
    fails(c6.i6a, "I6a", h)


def test_i6a_prime():
    h = H(); stopped(h)
    h.add("nemesis", 5.0, fault="kill", target="vmm:m2", t_send=5.0, pid_map={"41": ["m2"]}, trigger="t")
    h.ev("m2", "stopped", 5.01)
    assert run(c6.i6a_prime, h) == []
    h = H(); h.ev("m2", "stopped", 5.01)
    fails(c6.i6a_prime, "I6a'", h)
    h = H(); h.add("nemesis", 5.0, fault="kill", target="vmm:m3", t_send=5.0, pid_map={"41": ["m3"]}, trigger="t")
    h.ev("m2", "stopped", 5.01)  # the fault hit another machine
    fails(c6.i6a_prime, "I6a'", h)
    h = H(); h.op("stop", "m2", 1.0, 1.004); h.ev("m2", "stopped", 1.0 + P["B"] + 1)  # cause too old
    fails(c6.i6a_prime, "I6a'", h)


def created(h):
    h.op("create", "m1", 1.0, 1.004, args={"disk_bytes": 1024, "addr": "X", "lineage": "L"})
    h.ev("m1", "running", 1.003)
    h.op("create", "m2", 1.01, 1.014, args={"disk_bytes": 1024, "addr": "Y", "lineage": "L2"})
    h.ev("m2", "running", 1.013)
    h.settled(1.1)


def test_i6b():
    h = H(); created(h); h.pr("size", 1.2, mem_bytes=1, disk_bytes=1024)
    h.pr("echo_req", 1.15, token="t1"); h.pr("echo", 1.2, token="t1"); h.pr("echo", 1.0, token="t1")  # unsettled is fine
    h.pr("echo", 1.2, m="m2", token="nobody-asked")  # no echo_req names it: not judged
    h.pr("echo", 1.2, m=None, token="t1")  # unattributed: not judged
    h.op("grow", "m1", 1.3, 1.31, args={"disk_bytes": 2048}); h.pr("size", 1.305, disk_bytes=1)  # unsettled
    assert run(c6.i6b, h) == []
    h = H(); created(h); h.pr("size", 1.2, mem_bytes=1, disk_bytes=4096)
    fails(c6.i6b, "I6b", h)
    h = H(); created(h); h.pr("echo_req", 1.15, token="t1"); h.pr("echo", 1.2, m="m2", token="t1")
    fails(c6.i6b, "I6b", h)
    # #2979: m1 asked, is removed, m2 is given m1's address and receives m1's flow; m2 holds the address now
    h = H(); created(h); h.pr("echo_req", 1.15, token="t1"); h.op("remove", "m1", 1.5, 1.504); h.ev("m1", "removed", 1.503)
    h.op("create", "m3", 1.6, 1.604, args={"addr": "X", "lineage": "L3"}); h.ev("m3", "running", 1.603); h.settled(1.7)
    h.pr("echo", 1.8, m="m3", token="t1")
    fails(c6.i6b, "I6b", h)
    h = H(); ts = stopped(h); h.settled(ts + 0.001); hb(h, ts + 3 * P["pi"], 10)
    fails(c6.i6b, "I6b", h)


@pytest.mark.parametrize("grow,guest,flagged", [
    ({"status": "ok", "answered": 2 << 30, "answer_ready": False}, 1 << 30, True),  # P: the image's size over the grow
    ({"status": "error:VirtaxError.NotReady", "answered": None, "answer_ready": None}, 1 << 30, False),  # F: refused
    ({"status": "ok", "answered": 2 << 30, "answer_ready": True}, 2 << 30, False),  # grown once made: kept
])
def test_i6b_judges_a_2847_create_by_the_disk_bytes_it_records(grow, guest, flagged):
    """#2847: the create's args.disk_bytes (driver.py: the grow's answer, or the made size when refused) is the API size
    I6b's size part compares with the probe's settled `size` record."""
    pg = {"asked_ready": False, "made_size": 1 << 30, **grow}
    api = pg["answered"] if pg["status"] == "ok" else pg["made_size"]
    h = H()
    h.op("create", "m1", 1.0, 1.004, args={"disk_bytes": api, "probe_grow": pg, "probe_grow_early": 2 << 30,
                                           "addr": "X", "lineage": "L"})
    h.ev("m1", "running", 1.003); h.settled(1.1); h.pr("size", 1.2, mem_bytes=1, disk_bytes=guest)
    (judged,) = list(c6.i6b_sizes(Index(h.recs, {}, P)))
    assert judged[1]["args"]["disk_bytes"] == api
    if flagged:
        fails(c6.i6b, "I6b", h)
    else:
        assert run(c6.i6b, h) == []


def removed(h, pool, rt):
    h.op("create", "m1", 1.0, 1.004, args={"lineage": "L"}); h.ev("m1", "running", 1.003)
    h.op("remove", "m1", 2.0, 2.004); h.ev("m1", "removed", 2.003)
    h.add("harness", rt, kind="settled", pool_used=pool)


def test_i6c():
    env = {"pool_baseline": 10_000}
    h = H(); removed(h, 10_000 + P["delta_pool"], 2.1)
    assert run(c6.i6c, h, env) == []
    h = H(); removed(h, 10_000 + P["delta_pool"] + 1, 2.1)
    fails(c6.i6c, "I6c", h, env)
    h = H(); removed(h, 10_000, 2.004 + P["B"] + 1)  # clean, but only after B
    fails(c6.i6c, "I6c", h, env)


def test_dedupe_and_purity():
    h = H(); stopped(h)
    h.ev("m1", "stopped", 9.0, at=1.003, eid=h.recs[1]["event_id"])  # re-sent on resume
    before = [dict(r) for r in h.recs]
    assert check(h.recs, {}, P) == check(list(reversed(h.recs)), {}, P) == []
    assert h.recs == before


@pytest.mark.parametrize("params", [P])
def test_every_clause_registered(params):
    from checker import CLAUSES
    assert len(CLAUSES) == 4 + 4 + 4 + 3 + 1 + 4


# ---------------------------------------------------------------- I6d (exploratory, never in check())
X = {"tau_frozen": 5.0}


def xflags(h):
    from checker import check_exploratory
    v = check_exploratory(h.recs, {}, P, X)
    assert all(set(x["record_ids"]) <= {r["id"] for r in h.recs} for x in v)
    return v


def beating(h, t0, t1, m="m1", boot="b1", skip=()):
    """Heartbeats of m every pi over [t0, t1), none inside any (lo, hi) of skip."""
    n = 0
    while t0 + n * P["pi"] < t1:
        t = t0 + n * P["pi"]
        n += 1
        if not any(lo < t < hi for lo, hi in skip):
            h.add("probe", t, machine=m, worker="w0", lineage="L", boot=boot, seq=n, kind="heartbeat")


def running_m1(h):
    h.op("create", "m1", 0.0, 1.0)
    h.ev("m1", "running", 1.001)


def test_i6d_a_running_unheld_guest_silent_past_tau():
    h = H(); running_m1(h); beating(h, 1.1, 30.0)
    assert xflags(h) == [] and check(h.recs, {}, P) == []
    h = H(); running_m1(h); beating(h, 1.1, 30.0, skip=[(10.0, 16.0)])  # 6 s silent
    v = xflags(h)
    assert [x["clause"] for x in v] == ["I6d"] and "silent 6.0" in v[0]["detail"]
    assert "I6d" not in flags(h)  # never part of the preregistered check
    h = H(); running_m1(h); beating(h, 1.1, 10.0); h.settled(25.0)  # silent from 10 s to the history's end
    assert [x["clause"] for x in xflags(h)] == ["I6d"]


def test_i6d_a_gap_just_under_tau_passes():
    h = H(); running_m1(h); beating(h, 1.1, 30.0, skip=[(10.0, 14.95)])
    assert xflags(h) == []


def test_i6d_excuses_holds_by_design():
    # a capture whose point is not ready: held from its request for at most B, then judged (#3052 on P)
    h = H(); running_m1(h)
    h.op("capture", "m1", 10.0, 10.01, args={"wait": False}, point="p1")
    beating(h, 1.1, 50.0, skip=[(10.0, 38.0)])  # 28 s silent, inside the B-long hold
    assert xflags(h) == []
    h = H(); running_m1(h)
    h.op("capture", "m1", 10.0, 10.01, args={"wait": False}, point="p1")
    beating(h, 1.1, 120.0, skip=[(10.0, 100.0)])  # frozen 90 s: 60 s of it past the hold
    v = xflags(h)
    assert len(v) == 1 and "silent 60.0" in v[0]["detail"]
    # pause to the resume's ack, hibernate to the wake's ack, a move to its ack
    for first, second, state in (("pause", "resume", "paused"), ("hibernate", "wake", "hibernated")):
        h = H(); running_m1(h)
        h.op(first, "m1", 10.0, 10.1); h.ev("m1", state, 10.05)
        h.op(second, "m1", 40.0, 41.0); h.ev("m1", "running", 40.9)
        beating(h, 1.1, 60.0, skip=[(10.0, 41.01)])
        assert xflags(h) == [], first
    h = H(); running_m1(h); h.op("move", "m1", 10.0, 25.0); beating(h, 1.1, 40.0, skip=[(10.0, 25.0)])
    assert xflags(h) == []


def test_i6d_judges_only_running_time_of_one_boot():
    # stopped, then started again: a new boot, the pair across boots is not judged
    h = H(); running_m1(h)
    h.op("stop", "m1", 10.0, 10.5); h.ev("m1", "stopped", 10.4)
    h.op("start", "m1", 30.0, 31.0); h.ev("m1", "running", 30.9)
    beating(h, 1.1, 10.0); beating(h, 45.0, 60.0, boot="b2")  # 14 s boot before the first heartbeat
    assert xflags(h) == []
    # a stop not waited for that takes its time: the guest is shut down from the request, not judged
    h = H(); running_m1(h)
    h.op("stop", "m1", 10.0, 10.01, args={"wait": False}); h.ev("m1", "stopped", 25.0)
    beating(h, 1.1, 10.0); h.settled(60.0)
    assert xflags(h) == []


def test_i6d_excuses_faults_but_not_pool_fill():
    for fault, flagged in (("restart", False), ("pool_fill", True)):
        h = H(); running_m1(h)
        h.add("nemesis", 10.0, fault=fault, target="virtax-storage", t_send=10.0, pid_map={}, trigger={})
        beating(h, 1.1, 40.0, skip=[(10.0, 20.0)])
        assert bool(xflags(h)) is flagged, fault


def test_exploratory_clauses_are_never_in_check():
    from checker import CLAUSES, EXPLORATORY
    from checker import i6d_frozen, i6e_hibernated, i6f_addresses, i6g_memory
    assert EXPLORATORY == [i6d_frozen.i6d, i6e_hibernated.i6e, i6f_addresses.i6f, i6g_memory.i6g]
    assert not set(EXPLORATORY) & set(CLAUSES)


# ---------------------------------------------------------------- I6e (exploratory): a hibernated machine stays still
def hibernated_m1(h, wait=True, event=True):
    """m1 runs with heartbeats, is hibernated at 10 s (acked 10.5 s) and woken at 40 s."""
    running_m1(h)
    h.op("hibernate", "m1", 10.0, 10.5, args={} if wait else {"wait": False})
    if event:
        h.ev("m1", "hibernated", 10.4)
    h.op("wake", "m1", 40.0, 41.0); h.ev("m1", "running", 40.9)
    beating(h, 1.1, 10.0); beating(h, 41.0, 50.0)


def i6e_only(h):
    return [x for x in xflags(h) if x["clause"] == "I6e"]


def test_i6e_a_hibernated_machine_captured_and_still_passes():
    h = H(); hibernated_m1(h)
    h.op("capture", "m1", 15.0, 15.1, point="p1"); h.op("capture", "m1", 20.0, 20.1, point="p1")
    h.pr("heartbeat", 10.5 + 0.03)  # sent before the pause, in flight within 2*pi of the settle
    assert i6e_only(h) == [] and check(h.recs, {}, P) == []


def test_i6e_a_capture_that_wakes_the_machine():
    h = H(); hibernated_m1(h)
    h.op("capture", "m1", 15.0, 15.1, point="p1")
    beating(h, 15.2, 20.0)  # heartbeats after the capture, no wake asked
    v = i6e_only(h)
    assert len(v) == 1 and "1 capture(s) of it asked before" in v[0]["detail"]
    assert "I6e" not in flags(h)  # never part of the preregistered check
    h = H(); hibernated_m1(h)
    h.op("capture", "m1", 15.0, 15.1, point="p1"); h.ev("m1", "running", 15.2)
    v = i6e_only(h)
    assert len(v) == 1 and "reported running" in v[0]["detail"]


def test_i6e_a_hibernated_machine_that_runs_with_no_op():
    h = H(); hibernated_m1(h); h.pr("heartbeat", 12.0)
    assert len(i6e_only(h)) == 1
    h = H(); hibernated_m1(h); h.pr("heartbeat", 12.0, host_rt=10.5 + 0.03)  # host service got it in flight
    assert i6e_only(h) == []


def test_i6e_span_ends_at_the_next_op_that_is_not_a_capture():
    h = H(); hibernated_m1(h); h.pr("heartbeat", 40.5)  # after the wake was asked
    assert i6e_only(h) == []
    h = H(); running_m1(h)
    h.op("hibernate", "m1", 10.0, 10.5); h.ev("m1", "hibernated", 10.4)
    h.op("stop", "m1", 20.0, 20.5); h.ev("m1", "stopped", 20.4)
    h.op("start", "m1", 30.0, 31.0); h.ev("m1", "running", 30.9)
    beating(h, 31.0, 40.0, boot="b2")
    assert i6e_only(h) == []


def test_i6e_excuses_faults_and_needs_the_hibernation_known():
    h = H(); hibernated_m1(h)
    h.add("nemesis", 11.0, fault="stop", target="virtax-worker", t_send=11.0, pid_map={}, trigger={})
    h.pr("heartbeat", 12.0)
    assert i6e_only(h) == []
    h = H(); hibernated_m1(h, wait=False, event=False); h.pr("heartbeat", 12.0)  # never seen hibernated: not judged
    assert i6e_only(h) == []
    h = H(); hibernated_m1(h, wait=False); h.pr("heartbeat", 12.0)  # not waited for, but its event came
    assert len(i6e_only(h)) == 1
    h = H(); hibernated_m1(h); h.pr("heartbeat", 12.0, m="m2")  # another machine
    assert i6e_only(h) == []


# ---------------------------------------------------------------- I6f (exploratory): one address per machine
def i6f_only(recs):
    from checker import check_exploratory
    return [x for x in check_exploratory(recs, {}, P, X) if x["clause"] == "I6f"]


def machines(h, *specs):
    for op, m, t, addr, kw in specs:
        h.op(op, m, t, t + 1.0, args={"addr": addr, **kw.get("args", {})}, point=kw.get("point"))
        h.ev(m, "running", t + 0.9)


def test_i6f_new_addresses_pass():
    h = H()
    machines(h, ("create", "m1", 0.0, "10.64.0.2", {}), ("capture", "m1", 5.0, None, {"point": "p1"}),
             ("start_from_point", "m2", 10.0, "10.64.0.3", {"point": "p1"}),
             ("fork", "m3", 20.0, "10.64.0.4", {"args": {"parent": "m1"}, "point": "p2"}))
    assert i6f_only(h.recs) == []


def test_i6f_a_copy_given_its_point_machines_address():
    h = H()
    machines(h, ("create", "m1", 0.0, "10.64.0.2", {}))
    h.op("capture", "m1", 5.0, 5.1, point="p1")
    h.op("hibernate", "m1", 6.0, 6.5); h.ev("m1", "hibernated", 6.4)  # keeps its address through hibernation
    machines(h, ("start_from_point", "m2", 10.0, "10.64.0.2", {"point": "p1"}))
    v = i6f_only(h.recs)
    assert len(v) == 1 and "the machine its point was captured of" in v[0]["detail"]
    h = H()
    machines(h, ("create", "m1", 0.0, "10.64.0.2", {}),
             ("fork", "m3", 20.0, "10.64.0.2", {"args": {"parent": "m1"}, "point": "p2"}))
    assert len(i6f_only(h.recs)) == 1


def test_i6f_any_two_live_machines_but_not_a_freed_address():
    h = H()
    machines(h, ("create", "m1", 0.0, "10.64.0.2", {}), ("create", "m2", 5.0, "10.64.0.2", {}))
    assert len(i6f_only(h.recs)) == 1
    h = H()  # m1 removed (asked) before m2 arrived: the address is free again (#2979 gives it on purpose)
    machines(h, ("create", "m1", 0.0, "10.64.0.2", {}))
    h.op("remove", "m1", 3.0, 3.5); h.ev("m1", "removed", 3.4)
    machines(h, ("create", "m2", 5.0, "10.64.0.2", {"args": {"address_of": "m1"}}))
    assert i6f_only(h.recs) == []
    h = H()  # a create that failed holds nothing
    machines(h, ("create", "m1", 0.0, "10.64.0.2", {}))
    h.op("create", "m2", 5.0, 35.0, status="error:timeout", args={"addr": "10.64.0.2"})
    assert i6f_only(h.recs) == []


# ---------------------------------------------------------------- I6g (exploratory): memory after a settled resize
MiB = 1 << 20


def shrunk_m1(h, read_memory, read_after=35.0, guest=1213, status="ok", read=True):
    """#2869's machine: made with 1,280 MiB, asked at 10 s to shrink to 256 MiB, the record read read_after s after
    the answer (10.1 s); the guest reports MemTotal `guest` MiB every 5 s to 80 s."""
    h.op("create", "m1", 0.0, 1.0, args={"memory": 1280 * MiB}); h.ev("m1", "running", 0.9)
    a = {"memory": 256 * MiB, "read_after_s": read_after, "answered_memory": 256 * MiB}
    if read:
        a.update(read_memory=read_memory, t_read=10.1 + read_after)
    h.op("resize", "m1", 10.0, 10.1, status=status, args=a)
    for k in range(16):
        h.pr("size", 1.0 + 5 * k, mem_bytes=guest * MiB, disk_bytes=0)


def i6g_only(recs):
    from checker import check_exploratory
    return [x for x in check_exploratory(recs, {}, P, X) if x["clause"] == "I6g"]


def test_i6g_the_size_asked_recorded_while_the_guest_keeps_its_memory():
    h = H()
    shrunk_m1(h, 256 * MiB)  # 0.1.25: the record says the size asked
    v = i6g_only(h.recs)
    assert len(v) == 1 and "recorded at 256 MiB" in v[0]["detail"] and "MemTotal 1213 MiB" in v[0]["detail"]
    assert check(h.recs, {}, P) == []  # never a Stage 1 clause


def test_i6g_the_record_at_what_the_machine_keeps_or_a_shrink_made_pass():
    h = H()
    shrunk_m1(h, 1280 * MiB)  # 0.1.26: recorded at what the machine keeps
    assert i6g_only(h.recs) == []
    h = H()
    shrunk_m1(h, 256 * MiB, guest=240)  # the guest gave the memory up
    assert i6g_only(h.recs) == []


def test_i6g_judges_only_a_settled_read_and_only_until_the_next_op():
    h = H()
    shrunk_m1(h, 256 * MiB, read_after=29.0)  # read less than B after the answer: the worker may still amend it
    assert i6g_only(h.recs) == []
    for kw in ({"read": False}, {"status": "error:OverMost"}):
        h = H()
        shrunk_m1(h, 256 * MiB, **kw)
        assert i6g_only(h.recs) == []
    h = H()
    shrunk_m1(h, 256 * MiB)
    h.op("stop", "m1", 45.2, 46.0, args={"force": True})  # before the first size record after the read (46 s)
    assert i6g_only(h.recs) == []


def test_i6g_excuses_a_faults_window():
    h = H()
    shrunk_m1(h, 256 * MiB)
    h.add("nemesis", 46.0, fault="kill", target="virtax-worker", t_send=46.0, pid_map={}, trigger={})
    assert i6g_only(h.recs) == []  # every size record after the read (46 s to 76 s) is within B of the fault
