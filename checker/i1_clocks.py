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
from ._history import NS, V, ok


def i1a(ix):
    out = []
    for key, s in ix.copies("clock").items():
        for a, b in zip(s, s[1:]):
            if b["mono"] < a["mono"]:
                out.append(V("I1a", [a, b], f"copy {key}: mono went back {a['mono'] - b['mono']} ns"))
    return out


def i1b(ix):
    eps = float(ix.p["epsilon_rt"])
    out = []
    for r in ix.probe["clock"]:
        h = r.get("host_rt", r["rt"])
        if not ix.settled(h):
            continue
        err = abs(r["real"] / NS - h)
        if err > eps + r.get("rtt", 0) / NS / 2:
            out.append(V("I1b", [r], f"realtime off by {err:.6f} s from the host service's receive time"))
    return out


def _suspension_instants(ix, machine):
    """(u, w) pairs: an instant u at which virtax has reported the machine suspended, and the earliest host time w at
    which its guest can run again."""
    out = []
    for o in ix.ops_on[machine]:
        if o["op"] not in ("pause", "hibernate") or not ok(o):
            continue
        w = ix.next_op_t(o)
        if (o.get("args") or {}).get("wait", True) is not False and o.get("t_ack") is not None:
            out.append((o["t_ack"], w))
        else:
            e = ix.terminal_record(o)
            if e is not None and e.get("state") in ("paused", "hibernated") and e["rt"] < w:
                out.append((e["rt"], w))
    moves = [o for o in ix.ops_on[machine] if o["op"] in ("move", "back")]
    for st in ix.moving_on[machine]:
        if st.get("step") == "SWITCHING_OVER":
            asked = [o["t_req"] for o in moves if o["t_req"] <= st["rt"]]
            out.append((st["rt"], asked[-1] if asked else st["rt"]))
    return sorted(out)


def i1c(ix):
    limit = (ix.pi + float(ix.p["epsilon_t"])) * NS
    out = []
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
            adv = b["mono"] - a["mono"]
            if adv > limit + ran_after:
                out.append(V("I1c", [a, b], f"guest clock ran {adv / NS:.6f} s across a suspension"
                                            f" (allowed {(limit + ran_after) / NS:.6f} s)"))
    return out


def _held_windows(ix, machine):
    """[start, end] host-clock spans in which virtax may hold `machine`'s guest still by design (I1d)."""
    w = []
    for o in ix.ops_on[machine]:
        t_ack = o.get("t_ack")
        if t_ack is None:
            continue
        if o["op"] == "capture":
            w.append((o["t_req"], min(ix.ready_t(o) if ok(o) else t_ack, o["t_req"] + ix.B)))
        elif o["op"] in ("move", "back", "start_from_point", "fork"):  # a new copy is held until it runs
            w.append((o["t_req"], t_ack))
        elif o["op"] in ("pause", "hibernate"):
            nxt = ix._next_ack.get(o["id"]) or ix.next_op_t(o)
            w.append((o["t_req"], nxt))
    w += [(o["t_req"], o["t_ack"]) for o in ix.ops
          if o["op"] == "fork" and (o.get("args") or {}).get("parent") == machine and o.get("t_ack") is not None]
    return w


def _overlap(lo, hi, windows):
    """Length of [lo, hi] covered by the union of `windows`."""
    total, end = 0.0, lo
    for a, b in sorted(windows):
        a, b = max(a, end), min(b, hi)
        if b > a:
            total += b - a
            end = b
    return total


def i1d(ix):
    eps = float(ix.p["epsilon_t"]) * NS
    held_on = {}
    out = []
    for r in ix.probe["timer"]:
        late = r["t1"] - (r["t0"] + r["d"])
        m = r.get("machine")
        if m not in held_on:
            held_on[m] = _held_windows(ix, m)
        t_end = r.get("host_rt", r["rt"])
        held = _overlap(t_end - (r["t1"] - r["t0"]) / NS, t_end, held_on[m]) * NS if late > eps else 0
        if late < 0 or late - held > eps:
            out.append(V("I1d", [r], f"timer fired {late} ns from its deadline"
                                     + (f", {held:.0f} ns of it while virtax held the guest" if held else "")))
    return out


CLAUSES = [i1a, i1b, i1c, i1d]
