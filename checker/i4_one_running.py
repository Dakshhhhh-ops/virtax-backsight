"""I4 exactly one running.

Heartbeats carry a strictly increasing seq kept in guest memory. For machine m:

I4a  no (boot, seq) value of m is received from two different workers
     (seq restarts when m boots again; resends are removed by the recorder).
I4b  ordered by R, m's heartbeat stream changes worker at most once per
     completed (status ok) move / back op on m, and each change comes after a
     distinct SWITCHING_OVER of such an op (matched greedily, earliest first,
     which is optimal for this one-sided matching).
I4c  for each ok stop / hibernate op o on m whose stopped / hibernated event e
     arrived: t_settle = max(t_ack(o), R(e)); over heartbeats h of m with
     t_settle < R(h) < t_req(next op on m):
         count <= k_inflight  and  every R(h) <= t_settle + 2*pi.
Detection floor: a double-running window shorter than pi is not seen.
"""
from collections import defaultdict
from ._history import V, ok


def _hb_by_machine(ix):
    g = defaultdict(list)
    for r in ix.probe["heartbeat"]:
        g[r.get("machine")].append(r)  # already in R order
    return g


def i4a(ix):
    out = []
    for m, hbs in _hb_by_machine(ix).items():
        first = {}
        for h in hbs:
            f = first.setdefault((h.get("boot"), h["seq"]), h)
            if f.get("worker") != h.get("worker"):
                out.append(V("I4a", [f, h], f"machine {m} seq {h['seq']} from {f.get('worker')} and {h.get('worker')}"))
    return out


def i4b(ix):
    out = []
    for m, hbs in _hb_by_machine(ix).items():
        so = []
        for o in ix.ops_on[m]:
            if o["op"] in ("move", "back") and ok(o):
                lo, hi = o["t_req"], ix.window_end(o)
                so += [s["rt"] for s in ix.moving_on[m]
                       if s.get("step") == "SWITCHING_OVER" and lo <= s["rt"] <= hi]
        so.sort()
        k = 0
        for a, b in zip(hbs, hbs[1:]):
            if a.get("worker") == b.get("worker"):
                continue
            if k < len(so) and so[k] < b["rt"]:
                k += 1
            else:
                out.append(V("I4b", [a, b], f"machine {m} switched {a.get('worker')}->{b.get('worker')} with no completed move"))
    return out


def i4c(ix):
    k_in, out = int(ix.p["k_inflight"]), []
    hbs_on = _hb_by_machine(ix)
    for o in ix.ops:
        if o["op"] not in ("stop", "hibernate") or not ok(o):
            continue
        m = o.get("machine")
        state = "stopped" if o["op"] == "stop" else "hibernated"
        e = next((e for e in ix.events_on[m] if e["rt"] >= o["t_req"] and e.get("state") == state), None)
        if e is None:
            continue  # unsettled op is I6a's business
        ts = max(o.get("t_ack") or e["rt"], e["rt"])
        nxt = ix.next_op_t(o)
        late = [h for h in hbs_on.get(m, []) if ts < h["rt"] < nxt]
        if len(late) > k_in:
            out.append(V("I4c", [o, *late[k_in:]], f"{len(late)} heartbeats after {o['op']} settled (k_inflight={k_in})"))
        tooLate = [h for h in late if h["rt"] > ts + 2 * ix.pi]
        if tooLate:
            out.append(V("I4c", [o, *tooLate], f"heartbeat {tooLate[0]['rt'] - ts:.4f} s after {o['op']} settled"))
    return out


CLAUSES = [i4a, i4b, i4c]
