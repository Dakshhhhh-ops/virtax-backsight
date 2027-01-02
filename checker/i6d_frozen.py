"""I6d  The API says running but the guest is frozen. EXPLORATORY: added 2027-01-02, after Stage 1; not preregistered,
never part of checker.check and never counted in Stage 1 (prereg/exploratory.yaml, docs/method.md).

Let H(r) = host_rt(r), or R(r) without it (as in I1b). For a machine m:
  running(m)  the host-clock time in which m's phase is `running`: the phase at t is the state of the latest of m's
              phase events (deduplicated) and the acks of m's ok ops the driver waited for whose terminal state is in
              checker._history.TERMINAL, at or before t;
  excused(m)  the union of the spans in which virtax may hold m's guest still by design, exactly I1d's
              (checker._history.Index.held_windows), the spans of m's stop and remove ops from t_req to the end of
              their window W(o) (the guest is shut down from the request on), and [t_send, t_send + B] of every
              nemesis fault other than pool_fill (a fault on virtax's own processes may stall the guest or the
              probe's line; pool_fill is not excused: virtax says a disk that waits for room in the pool does not stop
              its machine, #2210).
  silent(m, a, b) = | [a, b] & running(m) \\ excused(m) |.
I6d  forall machines m and consecutive heartbeats a, b of m in one boot, ordered by H:
         silent(m, H(a), H(b)) <= tau_frozen
     and for m's last heartbeat a: silent(m, H(a), T) <= tau_frozen, T the largest R in the history.
A guest that virtax reports running, and that is not held by any op or fault, sends a heartbeat every pi (20 ms);
silence of tau_frozen seconds of such time means it is not running (virtax #3052: a capture asked while the disk waits
for room in the pool holds the machine still for 30 s at each try, again and again, in phase running).

Not judged: the time from a boot's start (create, start, start from a point, fork) to its first heartbeat (the guest
boots, or the new copy reconnects); a gap across two boots. A lost heartbeat (probe outbox cap, docs/limits.md section
4) can invent silence; a probe that dies inside a running guest is reported as a frozen guest, which the P/F
comparison, not this clause, tells from a virtax bug.
"""
from collections import defaultdict
from ._history import TERMINAL, V, ok, overlap

_UNEXCUSED_FAULTS = ("pool_fill",)


def _running_spans(ix, m, t_end):
    changes = [(e["rt"], e["state"]) for e in ix.events_on[m] if e.get("state") is not None]
    changes += [(o["t_ack"], next(iter(TERMINAL[o["op"]]))) for o in ix.ops_on[m]
                if ok(o) and o["op"] in TERMINAL and o.get("t_ack") is not None
                and (o.get("args") or {}).get("wait", True) is not False]
    changes.sort(key=lambda c: c[0])
    spans, start = [], None
    for t, st in changes:
        if st == "running" and start is None:
            start = t
        elif st != "running" and start is not None:
            spans.append((start, t))
            start = None
    if start is not None:
        spans.append((start, t_end))
    return spans


def _excused(ix, m):
    w = list(ix.held_windows(m))
    w += [(o["t_req"], ix.settle_end(o)) for o in ix.ops_on[m] if o["op"] in ("stop", "remove")]
    w += [(f["t_send"], f["t_send"] + ix.B) for f in ix.faults if f.get("fault") not in _UNEXCUSED_FAULTS]
    return w


def _silent(lo, hi, running, excused):
    total = 0.0
    for s, e in running:
        a, b = max(s, lo), min(e, hi)
        if b > a:
            total += (b - a) - overlap(a, b, excused)
    return total


def i6d_margins(ix):
    """(silence s, tau_frozen s, m, a, b, H(a), end) for every gap I6d judges (b None: after m's last heartbeat, end
    = T); I6d fires when silence > tau_frozen."""
    tau = float(ix.p["tau_frozen"])
    t_end = ix.t_end
    by = defaultdict(list)
    for r in ix.probe["heartbeat"]:
        if r.get("machine") is not None:
            by[r["machine"]].append(r)
    for m, hbs in sorted(by.items()):
        hbs.sort(key=lambda r: r.get("host_rt", r["rt"]))
        running, excused = _running_spans(ix, m, t_end), _excused(ix, m)
        pairs = [(a, b) for a, b in zip(hbs, hbs[1:]) if a.get("boot") == b.get("boot")] + [(hbs[-1], None)]
        for a, b in pairs:
            lo = a.get("host_rt", a["rt"])
            hi = t_end if b is None else b.get("host_rt", b["rt"])
            yield _silent(lo, hi, running, excused), tau, m, a, b, lo, hi


def i6d(ix):
    return [V("I6d", [a] if b is None else [a, b],
              f"{m} silent {s:.3f} s of running, unheld time "
              + ("after its last heartbeat" if b is None else f"between two heartbeats {hi - lo:.3f} s apart"))
            for s, tau, m, a, b, lo, hi in i6d_margins(ix) if s > tau]


CLAUSES = [i6d]
