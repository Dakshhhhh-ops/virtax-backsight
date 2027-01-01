"""False alarms seen on real F arms (smoke runs on GitHub runners, results/quick, never counted), each kept as a
regression test built from the recorded history.

The fixtures in tests/fixtures/real/ are those histories cut down to the records the clause under test reads (every
driver, event, moving, nemesis and harness record, plus the probe kinds named in the file name's suffix), taken from
the run's artifact (`gh run download <run> -R Dakshhhhh-ops/virtax-backsight`). Names are
<row>-<arm>-<release>-<seed>-<clause>.jsonl.gz with the run id in FIXTURES below.
"""
import copy
import os
import sys

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import checker  # noqa: E402
from store import history  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "real")
PARAMS = yaml.safe_load(open(os.path.join(ROOT, "prereg", "prereg.yaml"), encoding="utf-8"))

# fixture -> the Actions run it was recorded in
FIXTURES = {
    "2058-F-0.1.21-13275012211763023420-i2b": 53147306268,
    "1987-F-0.1.20-13275012211763023420-i2b": 53148837222,
    "2447-F-0.1.25-13275012211763023420-i1c": 53148413090,
    "2051-F-0.1.22-5453916417506916005-i1c": 53144821752,
    "2051-F-0.1.22-5453916417506916005-i1c-pi": 53154424659,  # clocks from 0.3 s before each hibernation froze to 0.5 s after its wake
    "2058-P-0.1.20-14502255285767560638-i1b": 53141895848,  # probe records within 3 s of the settled marker
    "1987-F-0.1.20-13275012211763023420-i1d": 53148837222,  # timers, and heartbeats within 0.4 s of a late one
    "1987-F-0.1.20-13275012211763023420-i1d-copy": 53154433163,
}


def load(name):
    path = os.path.join(FIX, name + ".jsonl.gz")
    return history.fix_lineage(history.read_history(path)), history.read_env(path)


def clauses(h, env, params=PARAMS):
    return [v["clause"] for v in checker.check(h, env, params)]


def test_every_fixture_is_listed():
    names = {f[: -len(".jsonl.gz")] for f in os.listdir(FIX) if f.endswith(".jsonl.gz")}
    assert names == set(FIXTURES)


# --- I2b: a capture not waited for is cut after its ack -----------------------------------------------------------
# #2058 issues two captures with wait=False: each is acked in ~5 ms and its point is ready ~3.8 s later. The copies
# started from them begin at g* ~ 475,904 and 478,464 (their first canary_g), after the ack's window end (475,136 and
# 475,648): the guest is frozen for the cut after the ack, inside [t_ack, point_ready]. Ending the window at t_ack
# flagged both copies on every F trial; it ends at the point's readiness now.

@pytest.mark.parametrize("name", [n for n in FIXTURES if n.endswith("-i2b")])
def test_unwaited_capture_cut_before_readiness_is_legal(name):
    h, env = load(name)
    caps = [r for r in h if r["src"] == "driver" and r["op"] == "capture" and (r["args"] or {}).get("wait") is False]
    assert caps, "the fixture has no capture issued without waiting"
    assert "I2b" not in clauses(h, env)


@pytest.mark.parametrize("name", [n for n in FIXTURES if n.endswith("-i2b")])
def test_same_cut_after_a_waited_ack_is_still_flagged(name):
    """The same records with the captures marked waited (ready at the ack): the cut lies past the window, as it did
    under the old reading, so the clause still sees a cut later than the point's readiness."""
    h, env = load(name)
    h2 = []
    for r in h:
        if r["src"] == "driver" and r["op"] == "capture":
            r = copy.deepcopy(r)
            r["args"]["wait"] = True
        h2.append(r)
    assert "I2b" in clauses(h2, env)


@pytest.mark.parametrize("name", [n for n in FIXTURES if n.endswith("-i2b")])
def test_start_from_the_point_reports_readiness_without_its_event(name):
    """With no point_ready event in the history, the ack of the start from the point (the driver read the point
    ready first) ends the window."""
    h, env = load(name)
    h2 = [r for r in h if not (r["src"] == "event" and r.get("kind") == "point_ready")]
    assert len(h2) < len(h)
    assert "I2b" not in clauses(h2, env)


# --- I1c: the probe sampled the clock every 100 ms, not every pi -----------------------------------------------------
# #2447 F (0.1.25): across each of two pauses (25 s, 10 s) and two hibernations the guest clock advanced 0.100 to 0.102
# s, one 100 ms sample period of running time: it stood still, as 0.1.25 promises. I1c allows pi + epsilon_t = 25 ms
# between consecutive samples across a suspension, so the probe's period, not virtax, tripped it 4 of 4 times. The
# probe now samples every pi (probe/src/main.rs PI_MS, held to prereg `pi` by tests/test_config.py).

def _clock_period(h):
    s = sorted((r for r in h if r["src"] == "probe" and r.get("kind") == "clock"), key=lambda r: r["seq"])
    d = sorted(b["mono"] - a["mono"] for a, b in zip(s, s[1:]) if b["rt"] - a["rt"] < 1)
    return d[len(d) // 2] / 1e9


def test_2447_clock_stood_still_within_one_recorded_period():
    h, env = load("2447-F-0.1.25-13275012211763023420-i1c")
    period = _clock_period(h)
    assert 0.099 < period < 0.102  # the recorded period: 100 ms, five times pi
    assert "I1c" in clauses(h, env)  # with the preregistered pi
    assert "I1c" not in clauses(h, env, {**PARAMS, "pi": period})  # with the period the probe really used


EVERY_PAIR = {**PARAMS, "pi": -1000.0}  # an allowance below any advance: every pair I1c judges is reported


@pytest.mark.parametrize("name", ["2447-F-0.1.25-13275012211763023420-i1c", "2051-F-0.1.22-5453916417506916005-i1c",
                                  "2051-F-0.1.22-5453916417506916005-i1c-pi"])
def test_i1c_judges_the_pair_across_the_suspension(name):
    """Every judged pair reported: there must be one per ok pause or hibernate, and each must span the time the
    machine sat suspended (seconds), not two samples of a guest still running after the request. #2051's
    hibernations acked 12 to 14 s after their request; the guest ran on for most of that time."""
    h, env = load(name)
    pairs = [x for x in checker.check(h, env, EVERY_PAIR) if x["clause"] == "I1c"]
    byid = {r["id"]: r for r in h}
    susp = [r for r in h if r["src"] == "driver" and r["op"] in ("pause", "hibernate") and r["status"] == "ok"]
    assert len(pairs) == len(susp) > 0
    for x in pairs:
        a, b = (byid[i] for i in x["record_ids"])
        assert b["rt"] - a["rt"] > 1.0, (a["rt"], b["rt"])
        assert b["mono"] - a["mono"] < 0.2e9  # and across it the clock stood still


# With the clock sampled every pi (run 53154424659, after the probe fix), the pair across each #2051 wake advanced
# 36 to 44 ms: 16 to 24 ms past the next 20 ms deadline. The woken guest took that long to run its sampler, which the
# host sees: the sample reached the host service 0.39 to 0.41 s after the wake was asked. I1c allows what the guest
# could have run after the wake was asked, on top of pi + epsilon_t; a clock that ran on through the 14 s hibernation
# would have advanced 14 s.

def test_slow_wake_is_running_time_not_clock_advance():
    h, env = load("2051-F-0.1.22-5453916417506916005-i1c-pi")
    assert 0.0195 < _clock_period(h) < 0.0205
    pairs = [x for x in checker.check(h, env, EVERY_PAIR) if x["clause"] == "I1c"]
    byid = {r["id"]: r for r in h}
    adv = [byid[x["record_ids"][1]]["mono"] - byid[x["record_ids"][0]]["mono"] for x in pairs]
    assert len(adv) == 2 and all(PARAMS["pi"] + PARAMS["epsilon_t"] < a / 1e9 < 0.05 for a in adv)
    assert "I1c" not in clauses(h, env)


def test_a_clock_that_ran_through_the_hibernation_is_still_reported():
    h, env = load("2051-F-0.1.22-5453916417506916005-i1c-pi")
    pairs = [x for x in checker.check(h, env, EVERY_PAIR) if x["clause"] == "I1c"]
    byid = {r["id"]: r for r in h}
    a, b = (byid[i] for i in pairs[0]["record_ids"])
    held = int((b["rt"] - a["rt"]) * 1e9)  # pre-0.1.25 pause policy: the clock runs on by the time held
    ran = [dict(r, mono=r["mono"] + held) if r["src"] == "probe" and r.get("kind") == "clock"
           and r["machine"] == a["machine"] and r["seq"] >= b["seq"] else r for r in h]
    assert "I1c" in clauses(ran, env)


# --- I1b: the recorder leg lagged, not the guest clock ---------------------------------------------------------------
# #2058 P (0.1.20, a P arm but the clause is not the row's): one settled clock sample was 0.159 s off the recorder's
# rt. Over the same seconds the guest's real minus the host service's host_rt held at -0.015 s while rt - host_rt grew
# from 0.0002 to 0.144 s: a backlog draining between the host service and the recorder. I1b now compares with host_rt,
# stamped on the same host as the line arrives; rt only where host_rt is absent.

def _clocks(h):
    return [r for r in h if r["src"] == "probe" and r.get("kind") == "clock"]


def test_i1b_reads_host_rt_not_the_recorder_leg():
    h, env = load("2058-P-0.1.20-14502255285767560638-i1b")
    assert all("host_rt" in r for r in _clocks(h))
    assert max(r["rt"] - r["host_rt"] for r in _clocks(h)) > 0.1  # the backlog is in the fixture
    assert "I1b" not in clauses(h, env)
    stripped = [{k: v for k, v in r.items() if k != "host_rt"} if r in _clocks(h) else r for r in h]
    assert clauses(stripped, env).count("I1b") == 1  # without host_rt the rt fallback sees the lag, as before


def test_the_flagged_sample_was_taken_before_the_settled_marker():
    """The 0.159 s sample reached the recorder 4 ms after the settled marker but the host service had it 0.14 s
    before: it was sampled while unsettled, so settled() is asked at host_rt too. (That settled window lasts 5 ms,
    up to the cleanup's first op; a wrong guest clock against host_rt is what the real-skew liar run checks.)"""
    h, env = load("2058-P-0.1.20-14502255285767560638-i1b")
    st = next(r["rt"] for r in h if r["src"] == "harness" and r.get("kind") == "settled")
    flagged = next(r for r in _clocks(h) if r["rt"] > st and abs(r["real"] / 1e9 - r["rt"]) > 0.15)
    assert flagged["rt"] - st < 0.005 and flagged["host_rt"] < st - 0.1


# --- I1d: timers late by a capture's freeze ----------------------------------------------------------------------
# #1987 F (0.1.20) takes ~120 captures of a running machine. Four timers fired 6 to 90 ms late, each while a capture
# of its machine was in progress, and each across a gap of 60 to 120 ms in the guest's 20 ms heartbeats: the guest
# was frozen for the cut, and on 0.1.20 its clock ran on, so the timer came due while it could not run. I1d now
# excuses lateness up to the time its wait overlapped a hold virtax makes by design (capture, pause, hibernate,
# move, fork); a timer that fires early, or late beyond the hold plus epsilon_t, is still reported.

def _late_timers(h):
    eps = PARAMS["epsilon_t"] * 1e9
    return [r for r in h if r["src"] == "probe" and r.get("kind") == "timer" and r["t1"] - r["t0"] - r["d"] > eps]


def test_timers_late_by_a_capture_freeze_are_excused():
    h, env = load("1987-F-0.1.20-13275012211763023420-i1d")
    late = _late_timers(h)
    assert len(late) == 4
    hb = sorted((r for r in h if r["src"] == "probe" and r.get("kind") == "heartbeat"), key=lambda r: r["host_rt"])
    caps = [r for r in h if r["src"] == "driver" and r["op"] == "capture"]
    for t in late:
        t_end, wait = t["host_rt"], (t["t1"] - t["t0"]) / 1e9
        # a capture of the machine was in progress during the wait
        assert any(c["t_req"] < t_end and c["t_ack"] > t_end - wait for c in caps if c["machine"] == t["machine"])
        # and the guest's heartbeats stopped for longer than the lateness while it waited
        near = [r["host_rt"] for r in hb if t_end - wait - 0.2 <= r["host_rt"] <= t_end + 0.2]
        assert max(b - a for a, b in zip(near, near[1:])) > (t["t1"] - t["t0"] - t["d"]) / 1e9
    assert "I1d" not in clauses(h, env)


def test_the_same_timers_without_the_captures_are_late():
    h, env = load("1987-F-0.1.20-13275012211763023420-i1d")
    no_caps = [r for r in h if not (r["src"] == "driver" and r["op"] == "capture")]
    assert clauses(no_caps, env).count("I1d") == 4


def test_late_beyond_the_hold_is_still_reported():
    h, env = load("1987-F-0.1.20-13275012211763023420-i1d")
    t = _late_timers(h)[0]
    worse = [dict(r, t1=r["t1"] + int(5e9)) if r is t else r for r in h]  # 5 s more: far past any capture
    assert clauses(worse, env) == ["I1d"]


def test_a_copys_first_timer_spans_its_start_from_the_point():
    """#1987 F again (run 53154433163): six timers late, five of the parent inside captures and one (11 ms) the first
    timer of the machine started from the last point. That one was armed in the parent before the cut and fired in
    the copy, so its wait spans the start from the point, a hold of the copy until it runs."""
    h, env = load("1987-F-0.1.20-13275012211763023420-i1d-copy")
    sfp = next(r for r in h if r["src"] == "driver" and r["op"] == "start_from_point")
    late = _late_timers(h)
    (t,) = [r for r in late if r["machine"] == sfp["machine"]]
    assert len(late) == 6 and sfp["t_req"] < t["host_rt"] < sfp["t_ack"] + 0.1
    timers = [r for r in h if r["src"] == "probe" and r.get("kind") == "timer"]
    parent_boots = {r["boot"] for r in timers if r["machine"] != t["machine"]}
    assert t["boot"] in parent_boots  # the copy runs on in the parent's probe process: the timer came with the point
    assert t is min((r for r in timers if r["machine"] == t["machine"]), key=lambda r: r["host_rt"])
    assert "I1d" not in clauses(h, env)
    assert clauses([r for r in h if r is not sfp], env) == ["I1d"]
