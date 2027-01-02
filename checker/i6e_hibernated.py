"""I6e  A hibernated machine stays still, and capturing it does not wake it. EXPLORATORY: added 2027-01-02, after Stage
1; not preregistered, never part of checker.check and never counted in Stage 1 (prereg/exploratory.yaml,
docs/method.md).

What virtax documents (docs.virtax.dev, read 2027-01-02):
  concepts/points.md    "You can capture a running, paused or hibernated machine. Capturing a hibernated machine
                        doesn't wake it."
  build/hibernate.md    "Capture a point of it. The point is ready at once, and the machine stays hibernated."
  internals/machines-and-points.md  "The machine doesn't run again on that worker, even for an instant ... Capturing a
                        hibernated machine gives you a point from it, without waking it."
(boxd-sh/virtax PR #246, merged 2026-12-01, before every release Backsight runs: "a hibernated machine isn't woken for
it".)

Let H(r) = host_rt(r), or R(r) without it (as in I1b and I6d). For an ok hibernate h of machine m:
  next(h)  the t_req of the first op on m after h that is not a capture (a wake, start, stop, remove ...), or T, the
           largest R in the history. Captures of m asked meanwhile do not end the span: they must not wake it.
  t0(h)    max(t_ack(h), R(e)) for e the first `hibernated` event of m with R(e) in [t_req(h), next(h)); without such
           an event, t_ack(h) when the driver waited for h (its ack is the SDK's read of the phase); otherwise h is
           not judged.
  F        the union of [t_send(f), t_send(f) + B] over the nemesis faults f: a fault on virtax or the network can
           hold back lines the guest sent before the hibernation, and let them arrive late.
I6e  forall ok hibernates h of m:
       - no heartbeat r of m with H(r) in (t0(h) + 2*pi, next(h)) \\ F;
       - no `running` event of m with R in (t0(h), next(h)).
A hibernated machine holds no processor and its guest cannot send; lines it sent before it was paused may still be in
flight for 2*pi after the hibernation settles, the allowance I6b gives after every leave state (checker/i6_settle.py).
I6b judges heartbeats after a leave state only at settled instants, which a capture ends; I6e judges the whole
hibernation, captures in it included.

Not judged: a hibernate that failed, a hibernation the driver neither waited for nor saw reported, the span after the
op that ends it (a wake that runs it is legal). A heartbeat the host service could not attribute (machine null) is not
read. A machine whose address another machine got (I6f) can have that machine's heartbeats attributed to it.
"""
from ._history import V, ok


def _span(ix, h):
    m = h["machine"]
    later = [o for o in ix.ops_on[m] if o["t_req"] > h["t_req"] and o is not h]
    nxt = next((o["t_req"] for o in later if o["op"] != "capture"), ix.t_end)
    caps = [o for o in later if o["op"] == "capture" and o["t_req"] < nxt]
    ev = next((e for e in ix.events_on[m] if e.get("state") == "hibernated" and h["t_req"] <= e["rt"] < nxt), None)
    if ev is not None:
        t0 = max(h["t_ack"], ev["rt"])
    elif (h.get("args") or {}).get("wait", True) is not False:
        t0 = h["t_ack"]
    else:
        return None
    return t0, nxt, caps


def _with_captures(caps, t):
    asked = [c for c in caps if c["t_req"] <= t]
    return f", {len(asked)} capture(s) of it asked before" if asked else ""


def i6e(ix):
    out = []
    faults = [(f["t_send"], f["t_send"] + ix.B) for f in ix.faults]
    for h in ix.ops:
        if h["op"] != "hibernate" or not ok(h) or h.get("machine") is None or h.get("t_ack") is None:
            continue
        span = _span(ix, h)
        if span is None:
            continue
        t0, nxt, caps = span
        m = h["machine"]
        beats = [r for r in ix.probe["heartbeat"] if r.get("machine") == m
                 and t0 + 2 * ix.pi < r.get("host_rt", r["rt"]) < nxt
                 and not any(a <= r.get("host_rt", r["rt"]) <= b for a, b in faults)]
        if beats:
            r = min(beats, key=lambda r: r.get("host_rt", r["rt"]))
            t = r.get("host_rt", r["rt"])
            out.append(V("I6e", [h, r], f"{m} heartbeats {t - t0:.3f} s into its hibernation ({len(beats)} heartbeat(s)"
                                        f" before the next op on it{_with_captures(caps, t)})"))
        runs = [e for e in ix.events_on[m] if e.get("state") == "running" and t0 < e["rt"] < nxt]
        if runs:
            e = runs[0]
            out.append(V("I6e", [h, e], f"{m} reported running {e['rt'] - t0:.3f} s into its hibernation with no wake"
                                        f" or start asked{_with_captures(caps, e['rt'])}"))
    return out


CLAUSES = [i6e]
