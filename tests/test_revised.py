"""checker/revised.py: per deviation, a walk false alarm checker.check raises and check_revised excuses, and a real
violation of the same clause check_revised still catches; the killing mutants are still caught by it."""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from checker import check, check_exploratory  # noqa: E402
from checker.revised import DEVIATIONS, check_revised  # noqa: E402
from test_checker_unit import ENV, NS, P, H, clock  # noqa: E402


def s1(h, env=None):
    return {v["clause"] for v in check(h.recs, env or {}, P)}


def rev(h, env=None):
    v = check_revised(h.recs, env or {}, P)
    assert v["revised"] is True and v["deviations"] == sorted(DEVIATIONS)
    return {x["clause"] for x in v["violations"]}


def excused(clause, h, env=None):
    assert clause in s1(h, env), f"checker.check no longer fires {clause}: the case tests nothing"
    assert clause not in rev(h, env)


def caught(clause, h, env=None):
    assert clause in rev(h, env)


# ---------------------------------------------------------------- D1 I1b
def test_d1_cold_boot_clock_not_judged():
    h = H(); h.op("create", "m1", 0.1, 0.2, args={"lineage": "L"}); h.settled(0.5); clock(h, 1.0, 1, real=0.94)
    excused("I1b", h)
    h = H(); h.op("create", "m1", 0.1, 0.2); h.op("stop", "m1", 0.2, 0.3); h.op("start", "m1", 0.3, 0.4)
    h.settled(0.5); clock(h, 1.0, 1, real=0.94)
    excused("I1b", h)


def test_d1_restored_or_woken_clock_still_judged():
    h = H(); h.op("create", "m1", 0.1, 0.2); h.op("hibernate", "m1", 0.2, 0.3); h.op("wake", "m1", 0.3, 0.4)
    h.settled(0.5); clock(h, 1.0, 1, real=0.94)
    caught("I1b", h)
    h = H(); h.op("start_from_point", "m1", 0.1, 0.2, args={"lineage": "L"}, point="p1")
    h.settled(0.5); clock(h, 1.0, 1, real=0.94)
    caught("I1b", h)
    h = H(); h.settled(0.5); clock(h, 1.0, 1, real=0.94)  # no recorded op: judged as before
    caught("I1b", h)


# ---------------------------------------------------------------- D2 I2b, I2c
GOOD = [[44, "L", 300], [43, "L", 299], [45, "L", 45]]  # g* = 300 exactly


def fork_cut(h, pages, reports, boot="b2", m="mc", L="C", t=1.0, rt=1.005):
    for rt_g, g, b in reports:
        h.pr("canary_g", rt_g, m="mp", L="L", g=g, boot=b)
    h.op("fork", m, t, t + 0.004, args={"lineage": L, "parent": "mp"}, point=f"P{m}")
    return h.pr("canary_read", rt, m=m, L=L, pages=pages, before_first_write=True, boot=boot, seq=50)


def test_d2_i2b_window_from_the_cut_boot():
    # the parent reported up to 5000 in boot b1, was stopped and started (b2 counts from 256 again), then forked
    h = H(); fork_cut(h, GOOD, [(0.2, 5000, "b1"), (0.9, 256, "b2"), (1.1, 512, "b2")])
    excused("I2b", h, ENV)


def test_d2_i2b_only_the_copys_first_own_read():
    h = H(); fork_cut(h, GOOD, [(0.9, 256, "b2"), (1.1, 512, "b2")])
    h.pr("canary_read", 3.0, m="mc", L="C", pages=[[88, "L", 856], [87, "L", 855]], before_first_write=True,
         boot="b2", seq=90)  # after-wake hook read of the same copy
    excused("I2b", h, ENV)
    # a second copy S whose first line is the first copy's read, resent under S's machine
    h = H(); r = fork_cut(h, GOOD, [(0.9, 256, "b2"), (1.1, 512, "b2"), (1.9, 1024, "b2"), (2.2, 1280, "b2")])
    h.op("fork", "ms", 2.0, 2.004, args={"lineage": "S", "parent": "mp"}, point="Pms")
    h.pr("canary_read", 2.1, m="ms", L="S", pages=r["pages"], before_first_write=True, boot="b2", seq=50)
    excused("I2b", h, ENV)


def test_d2_i2b_real_cuts_still_caught():
    reps = [(0.2, 5000, "b1"), (0.9, 0, "b2"), (1.1, 256, "b2")]
    h = H(); fork_cut(h, [[88, "L", 600], [87, "L", 599], [89, "L", 345]], reps)  # too new for its own boot
    caught("I2b", h, ENV)
    h = H(); fork_cut(h, [[44, "L", 300], [43, "L", 43], [45, "L", 45]], reps)  # torn
    caught("I2b", h, ENV)
    h = H(); fork_cut(h, GOOD, [(0.9, 768, "b2"), (1.1, 1024, "b2")])  # older than reported before the capture
    caught("I2b", h, ENV)
    # a later read of the copy is not judged, but its first own read is even when a resend came before it
    h = H(); r = fork_cut(h, GOOD, [(0.9, 256, "b2"), (1.1, 512, "b2")])
    h.pr("canary_read", 1.004, m="mp", L="L", pages=[[1, "L", 1]], before_first_write=False, boot="b2", seq=7)
    h.pr("canary_read", 1.0045, m="mc", L="C", pages=[[1, "L", 1]], before_first_write=True, boot="b2", seq=7)
    h.recs.remove(r)
    h.pr("canary_read", 1.006, m="mc", L="C", pages=[[88, "L", 856], [87, "L", 855]], before_first_write=True,
         boot="b2", seq=51)
    caught("I2b", h, ENV)


def woken(h, pages, reports, boot="b2"):
    for rt, g, b in reports:
        h.pr("canary_g", rt, g=g, boot=b)
    h.op("wake", "m1", 1.0, 1.05)
    h.ev("m1", "running", 1.04)
    h.pr("canary_read", 1.1, pages=pages, before_first_write=False, boot=boot)


def test_d2_i2c_reads_its_own_boot():
    # boot b1 reached g 5000 before a stop; the start's boot b2 reported 512 before the hibernation
    h = H(); woken(h, [[44, "L", 556], [43, "L", 555]], [(0.2, 5000, "b1"), (0.9, 512, "b2")])
    excused("I2c", h)


def test_d2_i2c_stale_region_still_caught():
    h = H(); woken(h, [[44, "L", 300], [43, "L", 299], [45, "L", 45]], [(0.2, 5000, "b1"), (0.9, 512, "b2")])
    caught("I2c", h)
    h = H(); woken(h, [[44, "L", 556], [43, "L", 299]], [(0.9, 512, "b2")])  # a page lost a write
    caught("I2c", h)


# ---------------------------------------------------------------- D3 I3d
def fmt(h, rt, result, m, L, boot, disk_id="d1"):
    return h.pr("disk_format", rt, m=m, L=L, result=result, boot=boot, disk_id=disk_id, version=1,
                created_lineage="L", created_boot=boot, zeroed_to=1025)


def early_cut(h, boot, then="existing"):
    h.op("create", "m1", 0.9, 0.95, args={"lineage": "L"})
    h.op("fork", "m2", 0.96, 1.6, args={"lineage": "L2", "parent": "m1"}, point="p1")
    fmt(h, 1.0, "fresh", "m1", "L", "b1")  # the parent's open ends after the cut
    fmt(h, 1.7, "fresh", "m2", "L2", boot)  # the copy finishes the open it carried
    if then == "header_lost":
        h.pr("disk_format", 1.8, m="m2", L="L2", result="header_lost", boot=boot)
    else:
        fmt(h, 1.8, then, "m2", "L2", boot)
    return {"lineage_parent": {"L2": "L"}}


def test_d3_cut_before_the_first_disk_open():
    h = H(); env = early_cut(h, "b1")
    excused("I3d", h, env)


def test_d3_blank_point_disk_still_caught():
    h = H(); env = early_cut(h, "b9")  # a cold boot of the copy on a blank disk
    caught("I3d", h, env)
    h = H(); env = early_cut(h, "b1", then="header_lost")
    caught("I3d", h, env)
    h = H(); env = early_cut(h, "b1", then="fresh")  # formatted again
    caught("I3d", h, env)


# ---------------------------------------------------------------- D4 I1d
def timer_at(h, end, late_s, wait_s=0.1):
    t1 = int(wait_s * NS)
    return h.pr("timer", end, host_rt=end, t0=0, d=t1 - int(late_s * NS), t1=t1)


def test_d4_hold_spans_a_capture_of_the_hibernated_machine():
    h = H(); h.op("hibernate", "m1", 1.0, 1.1); h.op("capture", "m1", 2.0, 2.5, point="p1")
    h.op("wake", "m1", 3.0, 3.3); timer_at(h, 3.15, 0.05)  # late while the wake is under way
    excused("I1d", h)
    h = H(); h.op("pause", "m1", 1.0, 1.1); h.op("grow", "m1", 2.0, 2.5); h.op("resume", "m1", 3.0, 3.3)
    timer_at(h, 3.15, 0.05)
    excused("I1d", h)


def test_d4_late_or_early_timer_outside_a_hold_still_caught():
    h = H(); h.op("hibernate", "m1", 1.0, 1.1); h.op("capture", "m1", 2.0, 2.5, point="p1")
    h.op("wake", "m1", 3.0, 3.3); timer_at(h, 4.0, 0.05)  # after the wake's ack
    caught("I1d", h)
    h = H(); h.op("hibernate", "m1", 1.0, 1.1); h.op("capture", "m1", 2.0, 2.5, point="p1")
    h.op("wake", "m1", 3.0, 3.3); timer_at(h, 3.15, -0.001)  # early is never excused
    caught("I1d", h)


# ---------------------------------------------------------------- D5 I6a
def paused_then(h, change=True, resume_at=None, op="capture", status="error:timeout"):
    h.op("create", "m1", 0.1, 0.2, args={"lineage": "L"}); h.ev("m1", "running", 0.15)
    h.op("pause", "m1", 1.0, 1.01); h.ev("m1", "paused", 1.005)
    if change:
        h.op("plug", "m1", 2.0, 2.1)
    if op == "capture":
        h.op("capture", "m1", 3.0, 3.0 + P["B"] + 0.01, status=status, point="p1")
    else:
        h.op("fork", "m2", 3.0, 3.0 + P["B"] + 0.01, status=status, args={"lineage": "L2", "parent": "m1"})
    if resume_at is not None:
        h.op("resume", "m1", resume_at, resume_at + 0.01); h.ev("m1", "running", resume_at + 0.005)


def test_d5_capture_or_fork_waiting_for_a_device_change():
    h = H(); paused_then(h)
    excused("I6a", h)
    h = H(); paused_then(h, op="fork")
    excused("I6a", h)


def test_d5_other_slow_captures_still_caught():
    h = H(); paused_then(h, change=False)  # paused, no device change
    caught("I6a", h)
    h = H(); paused_then(h, resume_at=10.0)  # resumed within B and still not done
    caught("I6a", h)
    h = H(); h.op("create", "m1", 0.1, 0.2); h.ev("m1", "running", 0.15); h.op("plug", "m1", 2.0, 2.1)
    h.op("capture", "m1", 3.0, 3.0 + P["B"] + 0.01, status="error:timeout", point="p1")  # running machine
    caught("I6a", h)


# ---------------------------------------------------------------- the rest is checker.check
def test_untouched_clauses_and_histories_match_check():
    h = H(); h.op("stop", "m1", 1.0, 1.004)  # I6a event half, no terminal event
    h.pr("canary_read", 1.0, L="C", pages=[[1, "S", 1]], before_first_write=False)  # I2a
    assert check_revised(h.recs, ENV, P)["violations"] == check(h.recs, ENV, P)


def test_killing_mutants_still_caught():
    from mutants import EQUIVALENT, KILLING
    from reference_model import full_history, load_params
    from store.history import exploratory_params

    xp = exploratory_params()
    params = {**load_params(), **xp}

    def judge(h, env):
        return {v["clause"] for v in check_revised(h, env, params)["violations"] + check_exploratory(h, env, params, xp)}

    applied, missed, flagged = {n: 0 for n in KILLING}, [], []
    for seed in range(20):
        h, env = full_history(seed, params)
        assert judge(h, env) == set(), seed
        rng = random.Random(seed * 7919 + 1)
        for name, (fn, want) in KILLING.items():
            m = fn(h, env, params, rng)
            if m is not None:
                applied[name] += 1
                if want not in judge(*m):
                    missed.append((name, seed))
        for name, fn in EQUIVALENT.items():
            m = fn(h, env, params, rng)
            if m is not None and judge(*m):
                flagged.append((name, seed))
    assert all(applied.values()), applied
    assert not missed and not flagged, (missed, flagged)
