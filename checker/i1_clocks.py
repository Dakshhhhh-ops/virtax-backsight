"""I1 clocks.

Let C be the set of copies c = (machine, lineage, boot) and S_c the `clock`
probe samples of c ordered by probe seq (a reboot starts a new c).

I1a  forall c, forall consecutive s_i, s_{i+1} in S_c: mono(s_{i+1}) >= mono(s_i).
I1b  forall clock samples r with settled(H(r)):
         |real(r)/1e9 - H(r)| <= epsilon_rt + rtt(r)/2
     where H(r) = host_rt(r), the host service's receive time, stamped on the
     host the guest runs on as the line arrives, or R(r) for a record without
     host_rt (histories from a host service that does not stamp it).
     (rtt(r): the probe's last measured probe -> host service round trip, ns;
     0 if not recorded. H is the far end of exactly that leg. R is not used
     when host_rt is there: the host service -> recorder leg queues, and a
     backlog draining there delays R by up to hundreds of ms while the guest's
     clock is right.)
I1c  forall c, forall consecutive s_i, s_{i+1} in S_c that straddle a suspension
     instant u of c's machine, i.e. R(s_i) <= u <= R(s_{i+1}):
         mono(s_{i+1}) - mono(s_i) <= pi + epsilon_t + max(0, H(s_{i+1}) - w(u))
     (the 0.1.25+ policy: the guest clock stands still while suspended).
     A suspension instant is a moment virtax has reported the machine suspended:
     for an ok pause or hibernate o, t_ack(o) when the driver waited for it, else
     the R of its terminal event (checker._history.Index.terminal_record) if that
     precedes the next op on the machine; for a move or back, the R of a Moving
     SWITCHING_OVER step. (The request t_req is not one: virtax runs the guest on
     after it, for seconds before a hibernation, so the pair around t_req can be
     two samples of a running guest while the suspended pair goes unjudged.)
     w(u) is the earliest the guest can run again: t_req of the next op on the
     machine (the resume or wake) for a pause or hibernate, t_req of the move or
     back for a switch-over; H as in I1b. The guest clock may advance by what the
     guest ran: up to one sample period (pi + epsilon_t) before it froze, and no
     more after it than the host time from w(u) to s_{i+1}. A woken guest can be
     slow to take its next sample (16 to 24 ms past its deadline after the
     #2051 wakes, run 53154424659), which is running time, not clock advance
     while suspended; a clock that ran on through the suspension advances by the
     whole suspension (5 to 25 s on #2447).
     With several instants between the two samples the smallest w(u) counts.
I1d  forall `timer` records r of machine m:
         0 <= late(r)  and  late(r) - held(r) <= epsilon_t
     where late(r) = t1 - (t0 + d), and held(r) is how much of the timer's wait
     overlaps the times virtax may hold m's guest still by design: from t_req
     of a capture of m to its point's readiness (checker._history.Index.ready_t,
     at most B), from t_req of a fork of m to its ack, from t_req of a move or
     back to its ack, from t_req of the start from a point or fork that made m
     to its ack (a timer armed in the parent before the cut fires in the copy),
     and from t_req of a pause or hibernate to the ack of the next op on m (the
     resume or wake). The wait is placed on the host clock as
     [H(r) - (t1 - t0), H(r)], H(r) = host_rt(r), or R(r) without it. A guest
     clock that runs on through such a hold (virtax before 0.1.25 for a pause;
     a capture's freeze) makes a timer late by the hold, which is not a late
     timer; a timer firing before its deadline is never excused.

settled(t): a harness 'settled' marker precedes t with no op t_req or fault
t_send in between. host_rt and R are both the runner host's clock (one node).  All params are seconds; guest values are ns. The clock
record's `tsc` is raw cycles and no clause reads it.
"""
from bisect import bisect_left, bisect_right
from ._history import NS, V, ok, overlap


def i1a(ix):
    out = []
    for key, s in ix.copies("clock").items():
        for a, b in zip(s, s[1:]):
            if b["mono"] < a["mono"]:
                out.append(V("I1a", [a, b], f"copy {key}: mono went back {a['mono'] - b['mono']} ns"))
    return out


_RUN_OPS = ("create", "start", "start_from_point", "fork", "wake", "resume")


def _cold_booted(ix, r, t):
    """The latest ok op asked by t that let r's machine's guest run was a create or a start (a cold boot)."""
    ran = [o for o in ix.ops_on[r.get("machine")] if ok(o) and o["t_req"] <= t and o["op"] in _RUN_OPS]
    return bool(ran) and ran[-1]["op"] in ("create", "start")


def i1b_margins(ix, skip_cold_boot=False):
    """(error s, allowance s, sample) for every clock sample I1b judges; I1b fires when error > allowance.
    skip_cold_boot (checker/revised.py D1 only): a sample of a machine whose guest last ran from a cold boot is not
    judged; a machine with no recorded run op still is."""
    eps = float(ix.p["epsilon_rt"])
    for r in ix.probe["clock"]:
        h = r.get("host_rt", r["rt"])
        if skip_cold_boot and _cold_booted(ix, r, h):
            continue
        if ix.settled(h):
            yield abs(r["real"] / NS - h), eps + r.get("rtt", 0) / NS / 2, r


def i1b(ix, skip_cold_boot=False):
    return [V("I1b", [r], f"realtime off by {err:.6f} s from the host service's receive time")
            for err, allowed, r in i1b_margins(ix, skip_cold_boot) if err > allowed]


def _suspension_instants(ix, machine):
    """(u, w, kind) triples: an instant u at which virtax has reported the machine suspended, the earliest host time w
    at which its guest can run again, and the op that suspended it (pause, hibernate, move or back)."""
    out = []
    for o in ix.ops_on[machine]:
        if o["op"] not in ("pause", "hibernate") or not ok(o):
            continue
        w = ix.next_op_t(o)
        if (o.get("args") or {}).get("wait", True) is not False and o.get("t_ack") is not None:
            out.append((o["t_ack"], w, o["op"]))
        else:
            e = ix.terminal_record(o)
            if e is not None and e.get("state") in ("paused", "hibernated") and e["rt"] < w:
                out.append((e["rt"], w, o["op"]))
    moves = [o for o in ix.ops_on[machine] if o["op"] in ("move", "back")]
    for st in ix.moving_on[machine]:
        if st.get("step") == "SWITCHING_OVER":
            asked = [o for o in moves if o["t_req"] <= st["rt"]]
            out.append((st["rt"], asked[-1]["t_req"] if asked else st["rt"], asked[-1]["op"] if asked else "move"))
    return sorted(out)


def i1c_margins(ix):
    """(advance ns, allowance ns, a, b, kinds) for every pair of consecutive samples I1c judges (they straddle a
    suspension instant; kinds: the ops that suspended the machine between them); I1c fires when advance > allowance."""
    limit = (ix.pi + float(ix.p["epsilon_t"])) * NS
    for (m, _L, _boot), s in ix.copies("clock").items():
        inst = _suspension_instants(ix, m)
        if not inst:
            continue
        us = [x[0] for x in inst]
        for a, b in zip(s, s[1:]):
            j, k = bisect_left(us, a["rt"]), bisect_right(us, b["rt"])
            if j >= k:
                continue
            w = min(x[1] for x in inst[j:k])
            ran_after = max(0.0, b.get("host_rt", b["rt"]) - w) * NS
            yield b["mono"] - a["mono"], limit + ran_after, a, b, {x[2] for x in inst[j:k]}


def i1c(ix):
    return [V("I1c", [a, b], f"guest clock ran {adv / NS:.6f} s across a suspension (allowed {allowed / NS:.6f} s)")
            for adv, allowed, a, b, _kinds in i1c_margins(ix) if adv > allowed]


def i1d_margins(ix, hold_until_release=False):
    """(late ns, held ns, epsilon_t ns, timer) for every timer; I1d fires when late < 0 or late - held > epsilon_t.
    held is measured only for a timer late by more than epsilon_t (below that nothing can fire), else 0.
    hold_until_release: see Index.held_windows (checker/revised.py D4 only)."""
    eps = float(ix.p["epsilon_t"]) * NS
    held_on = {}
    for r in ix.probe["timer"]:
        late = r["t1"] - (r["t0"] + r["d"])
        m = r.get("machine")
        if m not in held_on:
            held_on[m] = ix.held_windows(m, hold_until_release)
        t_end = r.get("host_rt", r["rt"])
        held = overlap(t_end - (r["t1"] - r["t0"]) / NS, t_end, held_on[m]) * NS if late > eps else 0
        yield late, held, eps, r


def i1d(ix, hold_until_release=False):
    return [V("I1d", [r], f"timer fired {late} ns from its deadline"
                          + (f", {held:.0f} ns of it while virtax held the guest" if held else ""))
            for late, held, eps, r in i1d_margins(ix, hold_until_release) if late < 0 or late - held > eps]


CLAUSES = [i1a, i1b, i1c, i1d]
